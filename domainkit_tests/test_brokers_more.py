"""Brokers beside RabbitMQ: Redis Streams, NATS JetStream, Kafka, Amazon SQS.

Each is held to the port's contract: a message goes to one consumer,
which answers it once; a requeued one comes again; an unanswered one,
after ``REDELIVER_AFTER``, goes to another. Redis and NATS run as real
servers the tests start (skipped where the binaries are missing). Kafka
and SQS are fakes of their client and API, for their failures; with
``DOMAINKIT_TEST_KAFKA_URL`` and ``DOMAINKIT_TEST_SQS_URL`` (CI's
integration job: Kafka, and ElasticMQ for SQS) the contract runs against
real servers too (A28-TEST-03).
"""

import asyncio
import json
import os
import shutil
import socket
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Final

import httpx2
import pytest
from aiokafka.errors import (
    KafkaConnectionError,
    KafkaTimeoutError,
    MessageSizeTooLargeError,
    NotEnoughReplicasError,
    NotLeaderForPartitionError,
)

from domainkit.broker import BrokerRefused, BrokerUnavailable, Delivery
from domainkit.broker import kafka as kafka_module
from domainkit.broker.handler import connect_broker
from domainkit.broker.kafka import KafkaBroker
from domainkit.broker.nats_jetstream import NatsBroker
from domainkit.broker.pull import Fetched, PullBroker, Puller
from domainkit.broker.redis_streams import RedisStreamsBroker
from domainkit.broker.sqs import SqsBroker
from domainkit.conf import BrokerConfig
from domainkit.outbound import client as client_module
from domainkit.outbound.client import stub
from domainkit_tests.support.waiting import WAIT

pytestmark = pytest.mark.anyio

KAFKA_VARIABLE: Final = "DOMAINKIT_TEST_KAFKA_URL"
"""A Kafka broker the tests may make topics on: ``kafka://localhost:9092``."""
SQS_VARIABLE: Final = "DOMAINKIT_TEST_SQS_URL"
"""An SQS server the tests may make queues on (ElasticMQ in CI)."""


def config(url: str, **options: Any) -> BrokerConfig:  # noqa: ANN401
    """A broker's settings, prefixed ``t``."""
    return BrokerConfig(URL=url, PREFIX="t", **options)


async def exercise(broker: Any, queues: Sequence[str] = ("q", "r")) -> list[str]:  # noqa: ANN401
    """Publish five, requeue one once, answer all: what was handed out."""
    await broker.declare(queues)
    await broker.declare(queues)  # Declaring again changes nothing.
    for number in range(5):
        await broker.publish(
            queues[number % len(queues)],
            f"m{number}".encode(),
            message_id=f"id{number}",
        )
    seen: list[str] = []
    done = asyncio.Event()

    async def handle(delivery: Delivery) -> None:
        seen.append(f"{delivery.queue}:{delivery.body.decode()}:{delivery.message_id}")
        if delivery.body == b"m1" and sum("m1" in s for s in seen) == 1:
            await delivery.requeue()
            await delivery.ack()  # Only the first answer counts.
        else:
            await delivery.ack()
        if len(seen) == 6:
            done.set()

    subscription = await broker.consume(queues, 2, handle)
    try:
        await asyncio.wait_for(done.wait(), 20)
    finally:
        await subscription.cancel()
    return sorted(seen)


EXPECTED = [
    "q:m0:id0",
    "q:m2:id2",
    "q:m4:id4",
    "r:m1:id1",
    "r:m1:id1",
    "r:m3:id3",
]


def free_port() -> int:
    """A port nothing listens on."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def started(process: subprocess.Popen[bytes], ready: Callable[[], bool]) -> bool:
    """Whether ``process`` is ready before it exits, within ``WAIT`` seconds."""
    deadline = time.monotonic() + WAIT
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False  # It failed to start: its port was taken, say.
        if ready():
            return process.poll() is None
        time.sleep(0.05)
    return False


def answers(port: int) -> bool:
    """Whether something listens on ``port``."""
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) == 0


def stopped(process: subprocess.Popen[bytes]) -> None:
    """End ``process``, and wait until it has."""
    process.terminate()
    try:
        process.wait(5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(5)


@pytest.fixture
def redis_url() -> Iterator[str]:
    """A Redis server of the test's own.

    A port found free can be taken before the server binds it, by another
    pytest-xdist worker's server: a server that exits, or a port another
    Redis answers on, is tried again on another port (A28-TEST-09).
    """
    import redis

    binary = shutil.which("redis-server")
    if binary is None:
        pytest.skip("redis-server is not installed")
    for _ in range(5):
        port = free_port()
        process = subprocess.Popen(  # noqa: S603 - our own arguments.
            [binary, "--port", str(port), "--save", ""],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if started(process, lambda: answers(port)):  # noqa: B023 - called at once.
            with redis.Redis(port=port) as client:
                ours = client.info("server")["process_id"] == process.pid
            if ours:
                try:
                    yield f"redis://127.0.0.1:{port}/0"
                finally:
                    stopped(process)
                return
        stopped(process)
    pytest.fail("redis-server did not start on any of five ports")


@pytest.fixture
def nats_url(tmp_path: Path) -> Iterator[str]:
    """A NATS server with JetStream, of the test's own.

    It picks its own port (``-p -1``) and writes it to a file named after
    its process, so no other server can take it first (A28-TEST-09).
    """
    binary = shutil.which("nats-server")
    if binary is None:
        pytest.skip("nats-server is not installed")
    serving = ["-js", "-a", "127.0.0.1", "-p", "-1", "-sd", str(tmp_path)]
    process = subprocess.Popen(  # noqa: S603 - our own arguments.
        [binary, *serving, "--ports_file_dir", str(tmp_path)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    ports = tmp_path / f"{Path(binary).name}_{process.pid}.ports"
    try:
        if not started(process, ports.exists):
            pytest.fail(f"nats-server did not start (exit status {process.poll()})")
        [url] = json.loads(ports.read_text())["nats"]
        yield str(url)
    finally:
        stopped(process)


async def test_redis_streams_hold_to_the_contract(redis_url: str) -> None:
    """Each message once, a requeued one again; answered ones deleted."""
    broker = RedisStreamsBroker(config(redis_url))
    try:
        assert await exercise(broker) == EXPECTED
        assert await broker.client.xlen("t:q") == 0
        await broker.check()
    finally:
        await broker.close()


async def test_redis_hands_on_what_a_consumer_left(redis_url: str) -> None:
    """Taken and not answered: another consumer claims it after REDELIVER_AFTER."""
    first = RedisStreamsBroker(config(redis_url, REDELIVER_AFTER=0.2))
    second = RedisStreamsBroker(config(redis_url, REDELIVER_AFTER=0.2))
    await first.declare(["q"])
    await first.publish("q", b"lost", message_id="1")
    taken = await (await first.puller(["q"])).fetch(1)
    await asyncio.sleep(0.3)  # Its consumer went away.

    claimed = await (await second.puller(["q"])).fetch(1)

    assert [m.body for m in taken] == [b"lost"]
    assert [(m.body, m.message_id) for m in claimed] == [(b"lost", "1")]
    await first.close()
    await second.close()


async def test_an_unreachable_redis_is_unavailable() -> None:
    """Connection refused: BrokerUnavailable, naming the step."""
    broker = RedisStreamsBroker(
        config(f"redis://127.0.0.1:{free_port()}/0", CONNECT_TIMEOUT=0.5)
    )
    for step in (
        broker.check(),
        broker.publish("q", b"x", message_id="1"),
        broker.declare(["q"]),
    ):
        with pytest.raises(BrokerUnavailable, match="Redis could not be reached"):
            await step
    await broker.close()


async def test_redis_refuses_a_key_of_another_kind(redis_url: str) -> None:
    """A string where the stream would be: BrokerRefused."""
    broker = RedisStreamsBroker(config(redis_url))
    await broker.client.set("t:taken", "a string")
    with pytest.raises(BrokerRefused, match="stream 'taken'"):
        await broker.declare(["taken"])
    await broker.close()


async def test_rediss_passes_its_certificates() -> None:
    """A rediss:// URL hands the CA and the client certificate to redis-py."""
    broker = RedisStreamsBroker(
        BrokerConfig(
            URL="rediss://:pw@cache.internal:6380/0",
            PREFIX="t",
            TLS_CA="ca.pem",
            TLS_CERT="c.pem",
            TLS_KEY="k.pem",
        )
    )
    kwargs = broker.client.connection_pool.connection_kwargs
    assert (kwargs["ssl_ca_certs"], kwargs["ssl_certfile"]) == ("ca.pem", "c.pem")
    await broker.close()


async def test_nats_jetstream_holds_to_the_contract(nats_url: str) -> None:
    """Each message once (an id published twice is stored once), requeue again."""
    broker = NatsBroker(config(nats_url))
    try:
        await broker.declare(["q", "r"])
        await broker.publish("q", b"m0", message_id="id0")  # Before: stored once.
        assert await exercise(broker) == EXPECTED
        await broker.check()
        stranger = NatsBroker(BrokerConfig(URL=nats_url, PREFIX="none"))
        with pytest.raises(BrokerRefused):
            await stranger.publish("q", b"x", message_id="1")
        await stranger.close()
    finally:
        await broker.close()


async def test_nats_hands_on_what_a_consumer_left(nats_url: str) -> None:
    """Not answered within REDELIVER_AFTER: handed out again."""
    broker = NatsBroker(config(nats_url, REDELIVER_AFTER=0.5))
    await broker.declare(["slow"])
    await broker.publish("slow", b"lost", message_id="1")
    puller = await broker.puller(["slow"])
    taken = await puller.fetch(1)
    await asyncio.sleep(0.8)

    again = await puller.fetch(1)

    assert [m.body for m in taken] == [m.body for m in again] == [b"lost"]
    await again[0].handle.ack()
    assert await puller.fetch(1) == []
    await puller.close()
    await broker.close()


async def test_an_unreachable_nats_is_unavailable() -> None:
    """Nothing listening: BrokerUnavailable."""
    broker = NatsBroker(config(f"nats://127.0.0.1:{free_port()}", CONNECT_TIMEOUT=0.5))
    with pytest.raises(BrokerUnavailable, match="NATS could not be reached"):
        await broker.check()


async def test_nats_tls_and_failures_of_its_own(tmp_path: Path) -> None:
    """nats+tls:// connects with tls:// and a context; failures are named."""
    seen: dict[str, Any] = {}

    class Connection:
        def jetstream(self) -> Any:  # noqa: ANN401
            return JetStream()

        async def close(self) -> None:
            seen["closed"] = True

    class JetStream:
        async def account_info(self) -> None:
            raise RuntimeError("down")

        async def publish(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
            from nats.errors import TimeoutError as NatsTimeout

            raise NatsTimeout

        async def add_stream(self, config: Any) -> None:  # noqa: ANN401
            from nats.js.errors import BadRequestError

            raise BadRequestError(description="subjects overlap")

    async def connect(**options: Any) -> Connection:  # noqa: ANN401
        seen.update(options)
        return Connection()

    broker = NatsBroker(
        BrokerConfig(URL="nats+tls://u:p@nats.internal:4222", PREFIX="t"),
        connect=connect,
    )
    with pytest.raises(BrokerUnavailable, match="did not answer"):
        await broker.check()
    with pytest.raises(BrokerUnavailable, match="confirm in time"):
        await broker.publish("q", b"x", message_id="1")
    with pytest.raises(BrokerRefused, match="refused the stream"):
        await broker.declare(["q"])
    await broker.close()

    assert seen["servers"] == ["tls://u:p@nats.internal:4222"]
    assert seen["tls"] is not None
    assert seen["closed"]

    async def refuse(**options: Any) -> Connection:  # noqa: ANN401
        raise RuntimeError("auth")

    with pytest.raises(BrokerUnavailable, match="RuntimeError"):
        await NatsBroker(config("nats://h:4222"), connect=refuse).check()


class FakeKafka:
    """aiokafka's producer, consumer, and admin client, over lists in memory."""

    def __init__(self) -> None:  # noqa: C901
        """No topics; nothing committed."""
        self.topics: dict[str, list[tuple[bytes, list[tuple[str, bytes]]]]] = {}
        self.committed: dict[Any, int] = {}
        self.fail_start = False
        self.fail_send: Exception | None = None
        self.fail_commit = False
        self.commit_gate: asyncio.Event | None = None
        """Set: a commit waits for it, as one on its way to the cluster."""
        self.consumer_events: list[str] = []
        """The consumers' commits and stops, in order."""
        self.options: dict[str, Any] = {}
        fake = self

        class Admin:
            def __init__(self, **options: Any) -> None:  # noqa: ANN401
                fake.options = options

            async def start(self) -> None:
                pass

            async def create_topics(self, topics: list[Any]) -> None:
                from aiokafka.errors import TopicAlreadyExistsError

                for topic in topics:
                    if topic.name in fake.topics:
                        raise TopicAlreadyExistsError
                    fake.topics[topic.name] = []

            async def close(self) -> None:
                pass

        class Producer:
            def __init__(self, **options: Any) -> None:  # noqa: ANN401
                assert options["acks"] == "all"

            async def start(self) -> None:
                if fake.fail_start:
                    raise ConnectionError

            async def stop(self) -> None:
                pass

            async def send_and_wait(
                self,
                topic: str,
                value: bytes,
                headers: Any,  # noqa: ANN401
            ) -> None:
                if fake.fail_send is not None:
                    raise fake.fail_send
                if topic not in fake.topics:
                    raise KeyError(topic)
                fake.topics[topic].append((value, headers))

        class Record:
            def __init__(
                self,
                topic: str,
                offset: int,
                value: bytes,
                headers: Any,  # noqa: ANN401
            ) -> None:
                self.topic, self.offset, self.value, self.headers = (
                    topic,
                    offset,
                    value,
                    headers,
                )

        class Consumer:
            def __init__(self, *topics: str, **options: Any) -> None:  # noqa: ANN401
                self.topics = topics
                self.read = {t: fake.committed.get(t, 0) for t in topics}

            async def start(self) -> None:
                if fake.fail_start:
                    raise ConnectionError

            async def stop(self) -> None:
                fake.consumer_events.append("stop")

            async def getmany(
                self, timeout_ms: int, max_records: int
            ) -> dict[Any, Any]:
                batches: dict[Any, Any] = {}
                left = max_records
                for topic in self.topics:
                    records = fake.topics[topic][self.read[topic] :][:left]
                    if records:
                        start = self.read[topic]
                        batches[topic] = [
                            Record(topic, start + n, value, headers)
                            for n, (value, headers) in enumerate(records)
                        ]
                        self.read[topic] += len(records)
                        left -= len(records)
                if not batches:
                    await asyncio.sleep(0.01)
                return batches

            async def commit(self, offsets: dict[Any, int]) -> None:
                if fake.commit_gate is not None:
                    await fake.commit_gate.wait()
                if fake.fail_commit:
                    raise RuntimeError("rebalance")
                fake.committed.update(offsets)
                fake.consumer_events.append("commit")

        self.AIOKafkaAdminClient = Admin
        self.AIOKafkaProducer = Producer
        self.AIOKafkaConsumer = Consumer


async def test_kafka_holds_to_the_contract() -> None:
    """Topics made once; a requeued message published again; commits contiguous."""
    fake = FakeKafka()
    broker = KafkaBroker(config("kafka://k1:9092,k2:9092"), kafka=fake)

    assert await exercise(broker) == EXPECTED
    assert fake.options["bootstrap_servers"] == ["k1:9092", "k2:9092"]
    assert fake.committed == {"t.q": 3, "t.r": 3}  # m1 again at the end of t.r.
    await broker.check()
    await broker.close()


async def test_kafka_commits_only_what_every_earlier_message_has() -> None:
    """Answered out of order: the position waits for the first."""
    fake = FakeKafka()
    broker = KafkaBroker(config("kafka://k:9092"), kafka=fake)
    await broker.declare(["q"])
    for number in range(3):
        await broker.publish("q", b"x", message_id=str(number))
    puller = await broker.puller(["q"])
    first, second, third = await puller.fetch(3)

    await puller.ack(third)
    await puller.ack(second)
    assert fake.committed == {}
    await puller.ack(first)
    assert fake.committed == {"t.q": 3}
    fake.fail_commit = True
    await broker.publish("q", b"y", message_id="4")
    (fourth,) = await puller.fetch(1)
    await puller.ack(fourth)  # A refused commit is logged: delivered again later.
    await puller.close()


async def test_a_kafka_puller_closes_after_the_commits_on_their_way(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A delivery answering as its subscription is cancelled: close waits for it.

    A commit still on its way when the consumer stopped reconnected after
    the consumer had closed its connections, and left that one open: the
    flaky integration job of 2.13.
    """
    monkeypatch.setattr(kafka_module, "ANSWER_GRACE", 0.05)
    fake = FakeKafka()
    broker = KafkaBroker(config("kafka://k:9092"), kafka=fake)
    await broker.declare(["q"])
    for number in range(3):
        await broker.publish("q", b"x", message_id=str(number))
    puller = await broker.puller(["q"])
    first, second, third = await puller.fetch(3)
    fake.commit_gate = asyncio.Event()

    cancelled = asyncio.create_task(puller.ack(first))
    await asyncio.sleep(0)  # Its commit is on its way.
    cancelled.cancel()  # Its delivery goes; the commit it sent does not.
    await asyncio.gather(cancelled, return_exceptions=True)
    answering = asyncio.create_task(puller.ack(second))
    await asyncio.sleep(0)
    closing = asyncio.create_task(puller.close())
    await asyncio.sleep(0.01)
    assert fake.consumer_events == []  # Not stopped under the commits.
    fake.commit_gate.set()
    await closing
    await answering
    assert fake.consumer_events == ["commit", "commit", "stop"]
    assert fake.committed == {"t.q": 2}

    await puller.ack(third)  # Answered after close: nothing committed.
    assert fake.committed == {"t.q": 2}


async def test_a_kafka_puller_stops_a_commit_that_never_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A commit with no answer holds close for ``PUBLISH_TIMEOUT`` only."""
    monkeypatch.setattr(kafka_module, "ANSWER_GRACE", 0.05)
    fake = FakeKafka()
    broker = KafkaBroker(config("kafka://k:9092", PUBLISH_TIMEOUT=0.05), kafka=fake)
    await broker.declare(["q"])
    await broker.publish("q", b"x", message_id="1")
    puller = await broker.puller(["q"])
    (message,) = await puller.fetch(1)
    fake.commit_gate = asyncio.Event()
    answering = asyncio.create_task(puller.ack(message))
    await asyncio.sleep(0)

    await asyncio.wait_for(puller.close(), WAIT)
    assert fake.consumer_events == ["stop"]
    answering.cancel()
    await asyncio.gather(answering, return_exceptions=True)


async def test_kafka_failures_are_named() -> None:
    """No cluster, no topic, no answer in time; TLS and SASL options."""
    fake = FakeKafka()
    fake.fail_start = True
    broker = KafkaBroker(config("kafka://k:9092"), kafka=fake)
    with pytest.raises(BrokerUnavailable, match="ConnectionError"):
        await broker.check()
    with pytest.raises(BrokerUnavailable):
        await broker.puller(["q"])
    fake.fail_start = False
    with pytest.raises(BrokerRefused, match="KeyError"):
        await broker.publish("missing", b"x", message_id="1")
    # A cluster that cannot take it now is unavailable, which opens the
    # publishing breaker; one that never will, a refusal (user report W9).
    for transient in (
        KafkaConnectionError(),
        NotLeaderForPartitionError(),
        NotEnoughReplicasError(),
        KafkaTimeoutError(),
        ConnectionResetError(),
    ):
        fake.fail_send = transient
        with pytest.raises(BrokerUnavailable, match=type(transient).__name__):
            await broker.publish("missing", b"x", message_id="1")
    fake.fail_send = MessageSizeTooLargeError()
    with pytest.raises(BrokerRefused, match="MessageSizeTooLargeError"):
        await broker.publish("missing", b"x", message_id="1")
    fake.fail_send = None

    secure = KafkaBroker(
        BrokerConfig(URL="kafka+ssl://app:s%40cret@k:9093", PREFIX="t"), kafka=fake
    )
    options = secure.options()
    assert (options["security_protocol"], options["sasl_plain_password"]) == (
        "SASL_SSL",
        "s@cret",
    )
    plain = KafkaBroker(BrokerConfig(URL="kafka+ssl://k:9093", PREFIX="t"), kafka=fake)
    assert plain.options()["security_protocol"] == "SSL"
    sasl = KafkaBroker(BrokerConfig(URL="kafka://a:b@k:9092", PREFIX="t"), kafka=fake)
    assert sasl.options()["security_protocol"] == "SASL_PLAINTEXT"


def served(variable: str, what: str) -> str:
    """The URL of a server ``variable`` names, or skip: set it to ``what``."""
    url = os.environ.get(variable)
    if not url:
        pytest.skip(f"set {variable} to {what}")
    return url


def apart(url: str, **options: Any) -> BrokerConfig:  # noqa: ANN401
    """A broker's settings, under a prefix of the test's own: the server is shared."""
    return BrokerConfig(URL=url, PREFIX=f"t{uuid.uuid4().hex[:12]}", **options)


async def handed_out(puller: Puller) -> list[Fetched]:
    """What ``puller`` hands out first, asked until it does, ``WAIT`` at most."""
    async with asyncio.timeout(WAIT):
        while not (found := await puller.fetch(1)):
            pass
    return list(found)


async def test_a_kafka_cluster_holds_to_the_contract() -> None:
    """Against Kafka itself: aiokafka's group, commits and headers, not a fake.

    The fake above encodes how this project reads aiokafka; the cluster
    checks it (A28-TEST-03).
    """
    url = served(KAFKA_VARIABLE, "a Kafka broker, such as kafka://localhost:9092")
    broker = KafkaBroker(apart(url, REPLICAS=1, PARTITIONS=2))
    try:
        assert await exercise(broker) == EXPECTED
        await broker.check()
    finally:
        await broker.close()


async def test_kafka_hands_what_a_worker_left_to_another() -> None:
    """Taken, never answered, its consumer gone: the group's next one gets it."""
    url = served(KAFKA_VARIABLE, "a Kafka broker, such as kafka://localhost:9092")
    broker = KafkaBroker(apart(url, REPLICAS=1, PARTITIONS=1))
    try:
        await broker.declare(["q"])
        await broker.publish("q", b"left", message_id="1")
        first = await broker.puller(["q"])
        taken = await handed_out(first)
        await first.close()  # Its position was never committed.
        second = await broker.puller(["q"])
        again = await handed_out(second)
        await second.ack(again[0])
        await second.close()
    finally:
        await broker.close()

    assert [(m.body, m.message_id) for m in taken] == [(b"left", "1")]
    assert [(m.body, m.message_id) for m in again] == [(b"left", "1")]


class FakeSqs:
    """SQS's JSON API, over queues in memory."""

    def __init__(self) -> None:
        """No queues."""
        self.queues: dict[str, list[dict[str, Any]]] = {}
        self.hidden: dict[str, tuple[str, dict[str, Any]]] = {}
        self.attributes: dict[str, Any] = {}
        self.calls: list[str] = []
        self.down = False

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        """Answer one action."""
        if self.down:
            return httpx2.Response(
                503, json={"__type": "com.amazonaws.sqs#ServiceUnavailable"}
            )
        assert "/us-east-1/sqs/aws4_request" in request.headers["authorization"]
        action = request.headers["x-amz-target"].removeprefix("AmazonSQS.")
        self.calls.append(action)
        body = json.loads(request.content)
        if action == "CreateQueue":
            url = f"https://sqs.example/{body['QueueName']}"
            self.queues.setdefault(url, [])
            self.attributes = body["Attributes"]
            return httpx2.Response(200, json={"QueueUrl": url})
        if action == "ListQueues":
            return httpx2.Response(200, json={"QueueUrls": list(self.queues)})
        url = body["QueueUrl"]
        if url not in self.queues:
            return httpx2.Response(
                400, json={"__type": "com.amazonaws.sqs#QueueDoesNotExist"}
            )
        if action == "SendMessage":
            self.queues[url].append(
                {
                    "Body": body["MessageBody"],
                    "MessageAttributes": body["MessageAttributes"],
                }
            )
            return httpx2.Response(200, json={"MessageId": "x"})
        if action == "ReceiveMessage":
            taken = self.queues[url][: body["MaxNumberOfMessages"]]
            del self.queues[url][: len(taken)]
            messages = []
            for message in taken:
                receipt = f"r{len(self.hidden)}"
                self.hidden[receipt] = (url, message)
                messages.append({**message, "ReceiptHandle": receipt})
            return httpx2.Response(200, json={"Messages": messages} if messages else {})
        receipt = body["ReceiptHandle"]
        if action == "DeleteMessage":
            self.hidden.pop(receipt)
            return httpx2.Response(200, content=b"")
        assert action == "ChangeMessageVisibility"
        assert body["VisibilityTimeout"] == 0
        url, held = self.hidden.pop(receipt)
        self.queues[url].append(held)
        return httpx2.Response(200, content=b"")


@pytest.fixture
def sqs(monkeypatch: pytest.MonkeyPatch) -> FakeSqs:
    """SQS, answering every call of the test, whatever context it runs in."""
    fake = FakeSqs()
    monkeypatch.setattr(
        client_module,
        "_stub",
        ContextVar("stubbed", default=httpx2.MockTransport(fake)),  # noqa: B039
    )
    return fake


async def test_sqs_holds_to_the_contract(
    sqs: FakeSqs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Queues made once each; bodies in base64; delete and visibility 0.

    Closed, the broker closes its connections to SQS: it left them open,
    as a real server showed (A28-TEST-03).
    """
    broker = SqsBroker(config("sqs://AKID:secret@us-east-1", REDELIVER_AFTER=60))
    closed: list[object] = []
    close = type(broker.client).aclose

    async def closing(client: Any) -> None:  # noqa: ANN401 - an HttpClient.
        closed.append(client)
        await close(client)

    monkeypatch.setattr(type(broker.client), "aclose", closing)

    assert await exercise(broker) == EXPECTED
    assert sqs.calls.count("CreateQueue") == 2
    assert sqs.attributes["VisibilityTimeout"] == "60"
    assert all(not q for q in sqs.queues.values())
    await broker.check()
    await broker.close()
    assert closed == [broker.client]


async def test_sqs_refusals_and_outages(sqs: FakeSqs) -> None:
    """A queue SQS does not know is refused; a 503 or garbage is unavailable."""
    broker = SqsBroker(
        config("sqs://AKID:secret@us-east-1?endpoint=https://sqs.example/")
    )
    broker.urls["gone"] = "https://sqs.example/gone"
    with pytest.raises(BrokerRefused, match="QueueDoesNotExist"):
        await broker.publish("gone", b"x", message_id="1")
    sqs.down = True
    with pytest.raises(BrokerUnavailable, match="ServiceUnavailable"):
        await broker.check()
    with (
        stub(lambda request: httpx2.Response(200, text="<xml/>")),
        pytest.raises(BrokerUnavailable, match="without JSON"),
    ):
        await broker.check()
    with (
        stub(lambda request: httpx2.Response(200, json={})),
        pytest.raises(BrokerUnavailable, match="without a URL"),
    ):
        await broker.declare(["new"])

    def down(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no")

    with stub(down), pytest.raises(BrokerUnavailable, match="could not be reached"):
        await broker.check()


async def test_an_sqs_server_holds_to_the_contract() -> None:
    """Against an SQS server (ElasticMQ in CI): its JSON API, not a fake.

    The fake above encodes how this project reads the API (A28-TEST-03).
    """
    url = served(SQS_VARIABLE, "an SQS server, such as ElasticMQ")
    broker = SqsBroker(apart(url, REDELIVER_AFTER=60))
    try:
        assert await exercise(broker) == EXPECTED
        await broker.check()
    finally:
        await broker.close()


async def test_sqs_hands_what_a_worker_left_to_another() -> None:
    """Taken, never answered: visible again after ``REDELIVER_AFTER``, to another."""
    url = served(SQS_VARIABLE, "an SQS server, such as ElasticMQ")
    broker = SqsBroker(apart(url, REDELIVER_AFTER=1))
    try:
        await broker.declare(["q"])
        await broker.publish("q", b"left", message_id="1")
        taken = await handed_out(await broker.puller(["q"]))
        other = await broker.puller(["q"])
        again = await handed_out(other)
        await other.ack(again[0])
    finally:
        await broker.close()

    assert [(m.body, m.message_id) for m in taken] == [(b"left", "1")]
    assert [(m.body, m.message_id) for m in again] == [(b"left", "1")]


async def test_sqs_reads_a_body_that_is_not_base64() -> None:
    """A message another producer sent as text is read as its bytes."""
    from domainkit.broker.sqs import _SqsPuller

    message = _SqsPuller(SqsBroker(config("sqs://us-east-1")), [])._fetched(
        "q", "u", {"Body": "plain text!", "ReceiptHandle": "r"}
    )
    assert (message.body, message.message_id) == (b"plain text!", "")


class Flaky(Puller):
    """Fails ``failures`` times, then hands out one message, then nothing."""

    def __init__(self, failures: int) -> None:
        """Fail first."""
        self.failures = failures
        self.handed = False
        self.closed = False

    async def fetch(self, limit: int) -> Sequence[Fetched]:
        """Fail, then one message."""
        if self.failures:
            self.failures -= 1
            raise BrokerUnavailable("down")
        if self.handed:
            await asyncio.sleep(0.01)
            return []
        self.handed = True
        return [Fetched("q", b"x", "1", None)]

    async def ack(self, message: Fetched) -> None:
        """Nothing."""

    async def requeue(self, message: Fetched) -> None:
        """Nothing."""

    async def close(self) -> None:
        """Closed."""
        self.closed = True


class FlakyBroker(PullBroker):
    """A broker whose puller fails at first."""

    def __init__(self, puller: Flaky) -> None:
        """Hand out ``puller``."""
        super().__init__()
        self._puller = puller

    async def declare(self, queues: Any) -> None:  # noqa: ANN401
        """Nothing."""

    async def publish(self, queue: str, body: bytes, *, message_id: str) -> None:
        """Nothing."""

    async def puller(self, queues: Sequence[str]) -> Puller:
        """The flaky puller."""
        return self._puller


async def test_a_pump_waits_out_an_outage(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fetches that fail are logged and tried again; the message then comes."""
    from domainkit.broker import pull

    monkeypatch.setattr(pull, "FIRST_PAUSE", 0.01)
    flaky = Flaky(failures=2)
    broker = FlakyBroker(flaky)
    got = asyncio.Event()

    async def handle(delivery: Delivery) -> None:
        await delivery.ack()
        got.set()

    subscription = await broker.consume(["q"], 1, handle)
    await asyncio.wait_for(got.wait(), 5)
    await subscription.cancel()
    await broker.close()

    assert flaky.closed


def test_each_scheme_names_its_adapter() -> None:
    """redis, nats, kafka, sqs: their classes; amqp: RabbitMQ's."""
    for url, kind in (
        ("redis://h/0", RedisStreamsBroker),
        ("rediss://:pw@h/0", RedisStreamsBroker),
        ("nats://h:4222", NatsBroker),
        ("kafka://h:9092", KafkaBroker),
        ("sqs://eu-west-1", SqsBroker),
    ):
        assert isinstance(connect_broker(config(url)), kind)
    assert type(connect_broker(config("amqp://u:p@h/"))).__name__ == "RabbitMQBroker"


@pytest.mark.parametrize(
    ("url", "credentials"),
    [
        ("redis://:pw@h/0", True),
        ("redis://h/0", False),
        ("nats://u:p@h:4222", True),
        ("sqs://eu-west-1", True),
        ("kafka://h:9092", False),
    ],
)
def test_credentials_are_read_per_scheme(url: str, credentials: bool) -> None:
    """A password, a user, or SQS's signatures count as credentials."""
    assert config(url).has_credentials() is credentials
