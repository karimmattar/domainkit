# 0202. Seal a person's files in authenticated segments under a key made from theirs

- Status: Accepted
- Date: 2026-12-14

## Context

A project reported (user report U7) that a file holding a person's data,
a contract with their national ID or a payslip, outlived their erasure.
[0120](0120-seal-encrypted-fields-in-the-orm-bound-to-their-row-and-shred-a-person-by-destroying-their-key.md)
seals a person's fields under their own key, and erasing them destroys
the key, so no copy of a sealed field opens again. A file kept in a
bucket had no such key: it stayed in the bucket's versions and backups
in clear. The project sealed its files itself, whole in memory, with
the key ring's `seal`: each file took its size in memory and more per
request, and `serve` could not stream it.

### What was weighed

- **One sealed value per file** (the key ring's `seal`, as the project
  did): every byte in memory at once, on save and on read, and one tag
  for the whole file, so nothing can be served before all of it is
  checked.
- **A storage's own encryption** (a bucket's server-side keys): the key
  is the bucket's, not the person's. Erasing a person destroys no key,
  and whoever reads the bucket reads the file.
- **A random key per file, wrapped under the person's and kept in the
  header**: it opens the same way, but each file carries a wrapped key,
  a second format to version, for nothing a derived key does not give.
- **A library's streaming format** (libsodium's `secretstream`, age): a
  dependency that no extra installs today, and its own key handling to
  tie to the key ring's.
- **Segments each authenticated on its own, in the STREAM construction**
  [1]: a nonce made of the segment's number and a flag for the last, so
  a segment dropped, moved, or a file cut short does not open. Each
  segment is opened and checked before it is handed on, so reading is
  bounded by one segment. AES-256-GCM is what the key ring's own values
  use, through `cryptography`, which `domainkit.contrib.keys` needs
  already.

## Decision

`SealedStorage(storage, subject=...)` (`domainkit.storage.sealed`) keeps
its files in another storage, sealed, under the same names. A sealed
file is:

    DKS1 <key id, 32 hex digits> <salt, 16 bytes> <segment> ... <last segment>

- The header (52 bytes) names the format (`DKS1`) and the subject key
  that sealed the file, by its id, so a `SealedStorage` with no subject
  opens any file it sealed.
- The file's own key is HKDF-SHA256 of the subject's key, its info
  `domainkit:storage.sealed\x00` and the header: the random salt in the
  header makes a key of each file's own, so a counter is a safe nonce,
  and no key is stored beside the file.
- Each segment seals 64 KiB of the file (`SEGMENT`, the storages'
  `CHUNK_SIZE`), the last what is left (none, for an empty file), with
  AES-256-GCM and a 16-byte tag. Its nonce is 7 zero bytes, its number
  in 4 bytes big-endian, and 1 for the last segment or 0: a file has
  2^32 segments at most, 256 TiB. Its associated data is the header and
  the file's name, so a file renamed, or copied under another name, does
  not open.
- A file whose subject's key was destroyed raises `FileShredded`, a
  `FileMissing`: `serve` answers 404, as for a file deleted, and tells
  nothing of the erasure. A file that does not open raises
  `DecryptionFailed`.
- `url(name)` is `None`: what a client would fetch itself is sealed, so
  `serve` opens it.

## Consequences

- Saving and serving a sealed file stream, a segment at a time: memory
  is bounded by a segment, not by the file. An upload route whose
  storage is decided per request seals the upload as it is scanned.
- Once the subject is erased, no copy of the file opens, in the bucket,
  its versions or its backups. The sealed bytes stay until the file is
  deleted, as a sealed field's do.
- `DKS1` is fixed from 2.11: a file sealed by 2.11 opens in every later
  release. A change of the format takes a new magic, and the reader
  keeps `DKS1`.
- A file is bound to its name: a project that moves sealed files under
  other names, by hand or by a bucket's tools, opens them no more.
  A file under a new name is read and saved again through
  `SealedStorage`.
- Each save and open reads the subject's key in a transaction, its own
  or the writer's (`connection=`): a sealed file costs a query that a
  plain one does not.
- A file grows by 52 bytes, and by 16 a segment.

## Sources

1. Hoang, Reyhanitabar, Rogaway and Vizár, "Online Authenticated-Encryption and its Nonce-Reuse Misuse-Resistance", CRYPTO 2015 (the STREAM construction): <https://eprint.iacr.org/2015/189>
