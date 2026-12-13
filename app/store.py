"""Atomic state; callback functions must have no network or other external side effects."""
import copy
from contextlib import contextmanager
import json
import sqlite3
from pathlib import Path


class SQLiteStore:
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS docs (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, key):
        with self.connect() as db:
            row = db.execute("SELECT value FROM docs WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else None

    def list(self, collection):
        with self.connect() as db:
            rows = db.execute("SELECT value FROM docs WHERE key LIKE ?", (collection + "/%",)).fetchall()
            return [json.loads(row[0]) for row in rows]

    def atomic(self, keys, fn):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            values = {}
            for key in keys:
                row = db.execute("SELECT value FROM docs WHERE key=?", (key,)).fetchone()
                values[key] = json.loads(row[0]) if row else None
            result = fn(values)
            for key, value in values.items():
                if value is not None:
                    db.execute("INSERT OR REPLACE INTO docs VALUES (?,?)", (key, json.dumps(value)))
            return result


class FirestoreStore:
    def __init__(self, project, database="(default)"):
        from google.cloud import firestore
        self.db = firestore.Client(project=project, database=database)

    def get(self, key):
        return self.db.document(key).get().to_dict()

    def list(self, collection):
        return [snap.to_dict() for snap in self.db.collection(collection).stream()]

    def atomic(self, keys, fn):
        from google.cloud import firestore

        @firestore.transactional
        def run(transaction):
            refs = {key: self.db.document(key) for key in keys}
            values = {key: ref.get(transaction=transaction).to_dict() for key, ref in refs.items()}
            originals = copy.deepcopy(values)
            result = fn(values)
            for key, value in values.items():
                if value is not None and value != originals[key]:
                    transaction.set(refs[key], value)
            return result

        return run(self.db.transaction())


def save(store, key, value):
    def write(values):
        values[key] = value
    store.atomic([key], write)
