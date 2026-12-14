# An SMS provider of your own

This recipe connects `domainkit.contrib.notifications` to a text-message
provider that domainkit does not ship: one with a JSON API and a bearer
token.

## The problem

`domainkit.contrib.notifications` sends text messages through the
outbox, by an `SmsBackend`. Twilio, Vonage, SNS, Unifonic, and Huawei's
SMN come with it ([mail.md](../mail.md#text-messages-and-push-notifications)).
Your provider is another one. You want its messages to leave with the
commit, to be retried when the provider fails, and to keep secret the
text they carry.

A backend of your own is a class with one method, on the base the
built-in providers share.

You need a project with `domainkit[sqlite,testing,httpclient]` installed.
Every step here is run as written by `domainkit_tests/test_recipes.py`.

## The solution

### Step 1: make a project

```bash
domainkit init alertsAPI alerts
cd alerts
python manage.py makemigrations -m "auth"
python manage.py migrate
```

### Step 2: write the backend

A backend subclasses `ProviderSmsBackend` (public since 2.11), and
answers `send`: it sends one message, and raises `self.refused(code)`
when the provider refuses it. The base does the rest:

- Every backend made shares one `HttpClient` per timeout
  (`shared_client`). The worker makes a backend for each message it
  sends, so a client made in `__init__` would open new connections for
  each, and its circuit breaker would never count two failures.
- `send_messages` sends each message through `reached`: a call that
  fails (a timeout, a connection refused, an open circuit) is
  `NotificationFailed` with the code `unreachable`, which the worker
  tries again.
- `refused(code)` keeps the provider's code (`code=`), and is
  `NotificationRefused` for one of `lasting`, the codes of a message the
  provider will refuse again (a number that is not one, a recipient who
  opted out): the worker does not try it again.

The backend reads its settings from `NOTIFICATIONS["SMS_OPTIONS"]` into
its `Options`, a `ProviderOptions`: every key is checked, `TIMEOUT` is 10
seconds unless set, and an error names the option it refuses, never a
value given, so a missing `SENDER` never prints the token in the error
startup logs. Send the message's id (`message.message_id`) as the
provider's own id for the message, so that it drops a copy a retry sends
again. Make a new file, `src/config/sms.py`:

```python title="src/config/sms.py (new file)"
"""Text messages through Example SMS's JSON API."""

from domainkit.contrib.notifications import SmsMessage
from domainkit.contrib.notifications.sms import (
    ProviderOptions,
    ProviderSmsBackend,
    json_of,
)
from pydantic import SecretStr


class ExampleOptions(ProviderOptions):
    """``NOTIFICATIONS["SMS_OPTIONS"]``: where the API is, its token, the sender."""

    URL: str = "https://api.example-sms.com"
    TOKEN: SecretStr
    SENDER: str


class ExampleSmsBackend(ProviderSmsBackend):
    """POST each message to ``/v1/messages``, with the account's token."""

    name = "Example SMS"
    Options = ExampleOptions
    options: ExampleOptions
    lasting = frozenset({"invalid_number", "opted_out"})
    """The provider's codes for a message it will refuse again, as it is."""

    async def send(self, message: SmsMessage) -> None:
        """Send one message; a refusal names the provider's code, never the text."""
        token = self.options.TOKEN.get_secret_value()
        answer = await self.client.post(
            f"{self.options.URL}/v1/messages",
            json={
                "id": str(message.message_id),
                "to": message.to,
                "text": message.body,
                "from": message.sender or self.options.SENDER,
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        if answer.status_code != 201:
            body = json_of(answer) or {}
            raise self.refused(body.get("code", answer.status_code))
```

### Step 3: install the app and name the backend

Install the notifications app, and name the backend and its options, in
`src/config/settings/base.py`. The token comes from the environment:

```python title="src/config/settings/base.py"
INSTALLED_DOMAINS = [*INSTALLED_DOMAINS, "domainkit.contrib.notifications"]
NOTIFICATIONS = {
    "SMS_BACKEND": "config.sms.ExampleSmsBackend",
    "SMS_OPTIONS": {
        "TOKEN": env.str("SMS_TOKEN", "test-token"),
        "SENDER": "Alerts",
    },
}
```

A use case now queues a message with `send_sms(to, body, uow=uow)`. The
message leaves with the commit, and the worker hands it to the backend.

### Step 4: test the backend

`stub` sends the calls made in its block to a function instead of the
network. So the test sees each request, and chooses the answer. `db`
starts the project's domains (and an empty database) for the test. Make
a new file, `tests/test_sms.py`:

```python title="tests/test_sms.py (new file)"
"""The backend posts each message with the token, and reports a refusal."""

import json

import httpx2
import pytest
from domainkit.contrib.notifications import (
    NotificationFailed,
    NotificationRefused,
    SmsMessage,
)
from domainkit.outbound.client import stub

from config.sms import ExampleSmsBackend

pytestmark = pytest.mark.anyio
MESSAGE = SmsMessage(to="+33612345678", body="Your code is 123456").prepared()


async def test_each_message_is_posted_with_the_token(db: None) -> None:
    """One POST per message, with the bearer token, the sender, and its id."""
    seen: list[httpx2.Request] = []

    def provider(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(201, json={"id": "m1"})

    with stub(provider):
        sent = await ExampleSmsBackend().send_messages([MESSAGE, MESSAGE])

    assert sent == 2
    assert len(seen) == 2
    assert seen[0].url == "https://api.example-sms.com/v1/messages"
    assert seen[0].headers["authorization"] == "Bearer test-token"
    assert json.loads(seen[0].content) == {
        "id": str(MESSAGE.message_id),
        "to": "+33612345678",
        "text": "Your code is 123456",
        "from": "Alerts",
    }


async def test_a_refusal_that_lasts_is_not_tried_again(db: None) -> None:
    """A lasting code is NotificationRefused; another, a failure retried."""
    with (
        stub(lambda request: httpx2.Response(400, json={"code": "opted_out"})),
        pytest.raises(NotificationRefused) as refused,
    ):
        await ExampleSmsBackend().send_messages([MESSAGE])
    with (
        stub(lambda request: httpx2.Response(503)),
        pytest.raises(NotificationFailed) as failed,
    ):
        await ExampleSmsBackend().send_messages([MESSAGE])

    assert refused.value.code == "opted_out"
    assert type(failed.value) is NotificationFailed
    assert failed.value.code == "503"
    assert "123456" not in str(refused.value)


async def test_a_provider_out_of_reach_is_a_failure_retried(db: None) -> None:
    """A timeout is NotificationFailed, coded unreachable, never httpx2's own."""

    def provider(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow", request=request)

    with stub(provider), pytest.raises(NotificationFailed) as failed:
        await ExampleSmsBackend().send_messages([MESSAGE])

    assert failed.value.code == "unreachable"


def test_a_missing_option_never_prints_the_token() -> None:
    """The error names the option, never a value given."""
    with pytest.raises(ValueError, match="SENDER") as refused:
        ExampleSmsBackend({"TOKEN": "secret-token"})

    assert "secret-token" not in str(refused.value)
```

Run the checks and the tests:

```bash
ruff check --fix .
ruff format --check .
pytest
```

## How it works

1. A use case calls `send_sms(to, body, uow=uow)`. The message is stored
   in the outbox, in the same transaction as the use case's changes.
2. After the commit, the worker takes the message, and calls
   `send_messages` of the backend that `NOTIFICATIONS["SMS_BACKEND"]`
   names.
3. If the backend raises `NotificationFailed`, the worker retries the
   message later, with the same `message_id`. After `MAX_ATTEMPTS`, it
   keeps the message as a dead letter (`manage.py messages list dead`).
   `NotificationRefused`, for a message the provider will refuse again (a
   code of `lasting`), is dead-lettered at once.
4. The worker makes a backend for each message. Its client is the one
   `shared_client` keeps for its timeout, so connections are reused, and
   the client's circuit breaker counts the provider's failures across
   messages: once it opens, a message fails at once (`CircuitOpen`, as
   `NotificationFailed`), until the provider answers again.

Keep the text out of errors: a message holds codes and personal data. The
backend's error above names the provider and its code, never the number
or the text; `ProviderOptions` keeps the options' values out of errors
too.

A mail service has the same shape: subclass
`domainkit.contrib.mail.backends.BaseEmailBackend`, answer
`send_messages`, and name it in `MAIL["BACKEND"]` ([mail.md](../mail.md)).

## See also

- [Mail and notifications](../mail.md): every setting of `MAIL` and
  `NOTIFICATIONS`.
- [Extension points](../reference/extension-points.md#backends): every
  backend you can write.
- [Runtime](../runtime.md#outgoing-http-calls): `HttpClient`, its
  timeouts, and its circuit breaker.
