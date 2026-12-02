# -*- coding: utf-8 -*-
"""
Tiny built-in database (MongoDB-style API) — কোনো বাইরের ওয়েবসাইট/অ্যাকাউন্ট লাগে না।
সব ডাটা একটি JSON ফাইলে সেভ হয় (DATA_DIR/db.json)।
"""
import copy
import json
import os
import threading
import time

_MISSING = object()


class _Res:
    def __init__(self, matched=0, modified=0, inserted_id=None):
        self.matched_count = matched
        self.modified_count = modified
        self.inserted_id = inserted_id


class _Cursor:
    def __init__(self, docs):
        self._docs = docs

    def sort(self, key, direction=1):
        self._docs.sort(key=lambda d: (d.get(key) is None, d.get(key)), reverse=(direction == -1))
        return self

    def limit(self, n):
        self._docs = self._docs[:n]
        return self

    def __iter__(self):
        return iter(self._docs)


def _get(doc, path):
    cur = doc
    for p in path.split("."):
        if isinstance(cur, dict) and p in cur:
            cur = cur[p]
        else:
            return _MISSING
    return cur


def _cond(val, cond):
    if isinstance(cond, dict) and cond and all(k.startswith("$") for k in cond):
        for op, arg in cond.items():
            if op == "$ne":
                if isinstance(val, list):
                    if arg in val:
                        return False
                elif val is not _MISSING and val == arg:
                    return False
            elif op == "$exists":
                if (val is not _MISSING) != bool(arg):
                    return False
            elif op in ("$gt", "$gte", "$lt", "$lte"):
                if val is _MISSING or val is None:
                    return False
                try:
                    if op == "$gt" and not val > arg:
                        return False
                    if op == "$gte" and not val >= arg:
                        return False
                    if op == "$lt" and not val < arg:
                        return False
                    if op == "$lte" and not val <= arg:
                        return False
                except TypeError:
                    return False
            elif op == "$in":
                if val not in arg:
                    return False
            else:
                raise ValueError("unsupported operator " + op)
        return True
    if isinstance(val, list) and not isinstance(cond, list):
        return cond in val
    return val is not _MISSING and val == cond


def _match(doc, flt):
    for k, c in (flt or {}).items():
        if k == "$or":
            if not any(_match(doc, f) for f in c):
                return False
        elif not _cond(_get(doc, k), c):
            return False
    return True


def _set_path(doc, path, value):
    parts = path.split(".")
    cur = doc
    for p in parts[:-1]:
        if not isinstance(cur.get(p), dict):
            cur[p] = {}
        cur = cur[p]
    cur[parts[-1]] = value


def _unset_path(doc, path):
    parts = path.split(".")
    cur = doc
    for p in parts[:-1]:
        cur = cur.get(p)
        if not isinstance(cur, dict):
            return
    cur.pop(parts[-1], None)


def _apply(doc, upd):
    for k, v in upd.get("$set", {}).items():
        _set_path(doc, k, copy.deepcopy(v))
    for k in upd.get("$unset", {}):
        _unset_path(doc, k)
    for k, v in upd.get("$inc", {}).items():
        cur = _get(doc, k)
        _set_path(doc, k, (0 if cur is _MISSING or cur is None else cur) + v)
    for k, v in upd.get("$push", {}).items():
        cur = _get(doc, k)
        if cur is _MISSING or not isinstance(cur, list):
            cur = []
            _set_path(doc, k, cur)
        cur.append(copy.deepcopy(v))


class Collection:
    def __init__(self, store, docs):
        self._s = store
        self._docs = docs  # list of dicts

    def _find(self, flt):
        return [d for d in self._docs if _match(d, flt)]

    def find_one(self, flt=None, *a, **k):
        with self._s.lock:
            for d in self._docs:
                if _match(d, flt):
                    return copy.deepcopy(d)
        return None

    def find(self, flt=None, *a, **k):
        with self._s.lock:
            return _Cursor([copy.deepcopy(d) for d in self._find(flt)])

    def count_documents(self, flt=None):
        with self._s.lock:
            return len(self._find(flt))

    def insert_one(self, doc):
        with self._s.lock:
            doc = copy.deepcopy(doc)
            if "_id" not in doc:
                doc["_id"] = self._s.next_id()
            self._docs.append(doc)
            self._s.dirty()
            return _Res(inserted_id=doc["_id"])

    def update_one(self, flt, upd, upsert=False):
        with self._s.lock:
            for d in self._docs:
                if _match(d, flt):
                    _apply(d, upd)
                    self._s.dirty()
                    return _Res(1, 1)
            if upsert:
                new = {k: v for k, v in (flt or {}).items() if not k.startswith("$") and not isinstance(v, dict)}
                _apply(new, upd)
                self._docs.append(new)
                self._s.dirty()
                return _Res(0, 1, new.get("_id"))
            return _Res(0, 0)

    def find_one_and_update(self, flt, upd):
        """returns the document as it was BEFORE the update (same as pymongo default)"""
        with self._s.lock:
            for d in self._docs:
                if _match(d, flt):
                    before = copy.deepcopy(d)
                    _apply(d, upd)
                    self._s.dirty()
                    return before
        return None

    def delete_one(self, flt):
        with self._s.lock:
            for i, d in enumerate(self._docs):
                if _match(d, flt):
                    del self._docs[i]
                    self._s.dirty()
                    return _Res(1, 1)
        return _Res(0, 0)


class Database:
    def __init__(self, store, name):
        self._s = store
        self._name = name

    def __getattr__(self, coll):
        if coll.startswith("_"):
            raise AttributeError(coll)
        return self._s.collection(self._name, coll)


class Store:
    """Firebase Realtime Database এ ডাটা রাখে। FIREBASE_KEY (সার্ভিস অ্যাকাউন্ট JSON) ও FIREBASE_DB_URL লাগে।"""

    def __init__(self):
        import firebase_admin
        from firebase_admin import credentials, db as fdb
        self.lock = threading.RLock()
        self._dirty = False
        self._counter = int(time.time())
        self._cols = {}
        cred = credentials.Certificate(json.loads(os.environ["FIREBASE_KEY"]))
        firebase_admin.initialize_app(cred, {"databaseURL": os.environ["FIREBASE_DB_URL"]})
        self._ref = fdb.reference("/bot_data")
        self.data = self._ref.get() or {}
        threading.Thread(target=self._saver, daemon=True).start()

    def __getitem__(self, name):
        return Database(self, name)

    def collection(self, db, coll):
        with self.lock:
            key = (db, coll)
            if key not in self._cols:
                docs = self.data.setdefault(db, {}).setdefault(coll, [])
                self._cols[key] = Collection(self, docs)
            return self._cols[key]

    def next_id(self):
        with self.lock:
            self._counter += 1
            return self._counter

    def dirty(self):
        self._dirty = True

    def save(self):
        with self.lock:
            if not self._dirty:
                return False
            snap = copy.deepcopy(self.data)
            self._dirty = False
        try:
            self._ref.set(snap)
            return True
        except Exception:
            with self.lock:
                self._dirty = True
            raise

    def flush(self):
        """বন্ধ হওয়ার, রিস্টার্টের বা আপডেটের আগে বাকি সব ডাটা Firebase এ লিখে দেয়"""
        try:
            with self.lock:
                self._dirty = True
            self.save()
            return True
        except Exception:
            return False

    def _saver(self):
        while True:
            time.sleep(1)
            try:
                self.save()
            except Exception:
                pass
