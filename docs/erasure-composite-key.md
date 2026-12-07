# Erase notes identified by workspace and local ID

An app often identifies a note by workspace plus local ID. The local ID is not a global ID: two workspaces can each own a `note-1`. The shipped `SQLiteAdapter` returns one scalar key column, so a key column of `local_id` cannot name both rows. Build a small direct adapter whose logical copy key is the composite pair, and scope the deletion to the exact tenant-bound subject. Start from [the conformance example](erasure-conformance.md).

## The failure a global ID assumption hides

Suppose the app derives one subject per user with a single global tenant. The same person carries the same subject ref into every workspace, and the same local ID appears in two of them.

```python
user = Subject.derive(secret, "app-global", "same-user", "fixture")
SQLiteAdapter(db, "notes", key_column="local_id").find(user)
# ValueError: multiple store rows use the same logical copy key
```

A scalar `local_id` is ambiguous. A receipt that says `note-1` cannot say which workspace lost its copy, and one `find` cannot name both rows. Derive the subject per workspace instead, so each workspace owns a distinct subject ref, and let the adapter speak in composite keys.

## A composite-key direct adapter

The adapter implements the synchronous `ErasureAdapter` protocol. `find` returns the composite keys, `delete` matches only the exact subject ref, and `verify_absent` performs the fresh read again.

```python
from setrya.drill import InputError
from setrya.erasure import Subject
from setrya.erasure.subject import identifier


class WorkspaceNoteAdapter:
    """Direct reads and erasure for notes identified by workspace and local ID."""

    proof = "direct"

    def __init__(self, connection, table="notes", *, workspace_column="workspace",
                 local_id_column="local_id", subject_column="setrya_subject"):
        self.db = connection
        self.table = table
        self.workspace = workspace_column
        self.local_id = local_id_column
        self.subject = subject_column

    def _scope(self, subject):
        if not isinstance(subject, Subject):
            raise InputError("expected a tenant-scoped Subject")
        return subject.ref

    def find(self, subject):
        rows = self.db.execute(
            f'SELECT "{self.workspace}", "{self.local_id}" FROM "{self.table}" '
            f'WHERE "{self.subject}" COLLATE BINARY = ?',
            (self._scope(subject),),
        ).fetchall()
        keys = set()
        for workspace, local_id in rows:
            key = identifier(f"{workspace}:{local_id}", "stored copy key")
            if key in keys:
                raise ValueError("multiple store rows use the same logical copy key")
            keys.add(key)
        return keys

    def delete(self, subject):
        with self.db:
            self.db.execute(
                f'DELETE FROM "{self.table}" WHERE "{self.subject}" COLLATE BINARY = ?',
                (self._scope(subject),),
            )

    def verify_absent(self, subject):
        return self.find(subject)
```

The delete scopes on the tenant-bound ref, never on `local_id`, so erasing the alpha subject cannot reach the beta row even though both rows answer to `note-1`. `COLLATE BINARY` keeps the subject match exact even when the column was created with a case-insensitive collation.

## Seed the same local ID in two workspaces

Give both workspaces a `note-1` and keep every row exclusive to one subject. The same person in two workspaces derives two different subject refs, because the tenant is part of the derivation. Write the ref into `setrya_subject` when the app creates the note. Then run the published conformance kit: it checks the exact key sets for both seeded subjects, deletes the first subject twice, and confirms the second subject survives both operations.

```python
import secrets
import sqlite3
from contextlib import closing

from setrya.erasure import Subject
from setrya.erasure.conformance import check_erasure_adapter

secret = secrets.token_bytes(32)
alpha = Subject.derive(secret, "workspace-alpha", "same-user", "fixture")
beta = Subject.derive(secret, "workspace-beta", "same-user", "fixture")
with closing(sqlite3.connect(":memory:")) as db:
    db.execute(
        "CREATE TABLE notes ("
        "workspace TEXT NOT NULL, local_id TEXT NOT NULL, "
        "setrya_subject TEXT NOT NULL, body TEXT NOT NULL, "
        "PRIMARY KEY (workspace, local_id))"
    )
    with db:
        db.executemany(
            "INSERT INTO notes VALUES (?, ?, ?, ?)",
            [
                ("workspace-alpha", "note-1", alpha.ref, "alpha copy of the note"),
                ("workspace-beta", "note-1", beta.ref, "beta copy of the note"),
            ],
        )
    check_erasure_adapter(
        WorkspaceNoteAdapter(db),
        subject=alpha,
        retained=beta,
        expected={"workspace-alpha:note-1"},
        retained_expected={"workspace-beta:note-1"},
    )
```

Repeated deletion of the alpha subject stays idempotent, and the beta workspace keeps `note-1` after both deletions. Run it in a local Python interpreter after installing Setrya, the same way as the [conformance example](erasure-conformance.md).

## Keep the composite keys unambiguous

- Choose a separator that cannot occur in either column. A colon that can appear in a workspace or local ID can make two different rows produce the same key, and `find` raises instead of guessing. Restrict the ID format, or hash the pair the way `memory_item_key` folds a namespace and key into one opaque key.
- Copy keys appear in receipts. Keep them opaque identifiers; `identifier` rejects anything outside `[A-Za-z0-9][A-Za-z0-9_./:@+-]{0,1023}`.
- The shipped `SQLiteAdapter` also refuses views and temporary tables and reads inside a snapshot. Keep those disciplines when you harden this example for a real store.
