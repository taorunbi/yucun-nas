"""Single-threaded, flat share filesystem for Samba. No object paths from clients."""
import errno
import itertools
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from werkzeug.exceptions import Conflict, HTTPException

from src import storage

MAX_FILE = 512 * 1024**2


def require(ok, error=errno.EACCES):
    if not ok:
        raise OSError(error, os.strerror(error))


@dataclass
class Handle:
    path: str
    row: sqlite3.Row
    stream: object
    writable: bool
    dirty: bool = False


class Gateway:
    def __init__(self, root, context):
        self.root = Path(root).resolve()
        self.context = context
        self.db = sqlite3.connect((self.root / "nas.db").as_uri() + "?mode=rw",
                                  uri=True, timeout=15, isolation_level=None,
                                  check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.handles = {}
        self.numbers = itertools.count(1)

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def event(self, user, op, title):
        self.db.execute("INSERT INTO events(actor,action,target,ts) VALUES(?,?,?,?)",
                        (user["name"], "SMB " + op, title, int(time.time())))

    def resolve(self, path, write=False):
        parts = path.strip("/").split("/")
        require(1 <= len(parts) <= 3 and re.fullmatch(r"yc[1-9][0-9]{0,16}", parts[0]))
        caller, _ = self.context()
        require(caller == parts[0] or caller == "root")
        user = self.db.execute("SELECT * FROM users WHERE id=?", (int(parts[0][2:]),)).fetchone()
        require(user)
        shares = self.db.execute("""SELECT s.*, CASE WHEN ?='admin' THEN 'write'
              ELSE a.mode END AS perm FROM shares s LEFT JOIN access a
              ON s.id=a.sid AND a.uid=? WHERE s.smb=1""", (user["role"], user["id"]))
        visible = {s["name"]: s for s in shares if s["perm"] in ("read", "write")}
        if len(parts) == 1:
            require(not write)
            return user, visible, None
        share = visible.get(parts[1])
        require(share)
        require(not write or (share["perm"] == "write" and user["role"] != "guest"))
        return user, share, parts[2] if len(parts) == 3 else None

    def lookup(self, path, write=False):
        user, share, name = self.resolve(path, write)
        require(name, errno.EISDIR)
        require(name not in (".", "..") and len(name.encode()) <= 240 and
                name.strip() == name and name.isprintable() and not set(name) & set('\\:*?"<>|'),
                errno.EINVAL)
        f = self.db.execute("SELECT * FROM files WHERE sid=? AND name=? AND deleted=0",
                            (share["id"], name)).fetchone()
        return user, share, name, f

    def getattr(self, path, fh=None):
        caller, uid = self.context()
        result = dict(st_mode=stat.S_IFDIR | 0o555, st_nlink=2, st_uid=uid, st_gid=0,
                      st_size=0, st_mtime=0, st_ctime=0, st_atime=0)
        if path == "/":
            return result
        _, s, name = self.resolve(path)
        if name:
            _, _, _, f = self.lookup(path)
            require(f, errno.ENOENT)
            result.update(st_mode=stat.S_IFREG | (0o600 if s["perm"] == "write" else 0o400),
                          st_nlink=1, st_size=f["size"], st_mtime=f["mtime"],
                          st_ctime=f["mtime"], st_atime=f["mtime"])
            for h in self.handles.values():
                if h.dirty and h.path == path:
                    result["st_size"] = os.fstat(h.stream.fileno()).st_size
        elif not isinstance(s, dict) and s["perm"] == "write":
            result["st_mode"] = stat.S_IFDIR | 0o700
        return result

    def readdir(self, path, fh):
        if path == "/":
            return [".", ".."]
        _, s, name = self.resolve(path)
        require(not name, errno.ENOTDIR)
        if isinstance(s, dict):
            return [".", "..", *s]
        storage.objects(self.root, storage.pool(self.db, s["pool"]))
        return [".", ".."] + [r[0] for r in self.db.execute(
            "SELECT name FROM files WHERE sid=? AND deleted=0", (s["id"],))]

    def statfs(self, path):
        folder = self.root
        remaining = None
        if path != "/":
            _, s, _ = self.resolve(path)
            if not isinstance(s, dict):
                p = storage.pool(self.db, s["pool"])
                folder = storage.objects(self.root, p)
                if p["quota"]:
                    remaining = max(0, p["quota"] - storage.usage(self.db, p["id"]))
        disk = shutil.disk_usage(folder)
        free = min(disk.free, remaining) if remaining is not None else disk.free
        return dict(f_bsize=4096, f_frsize=4096, f_blocks=disk.total // 4096,
                    f_bavail=free // 4096, f_bfree=free // 4096, f_namemax=240)

    def create(self, path, mode, fi=None):
        with self.transaction():
            user, s, name, f = self.lookup(path, True)
            require(not f, errno.EEXIST)
            p = storage.pool(self.db, s["pool"])
            with tempfile.TemporaryFile() as empty, storage.store(self.root, p, empty) as obj:
                self.db.execute("INSERT INTO files(sid,name,blob,size,sha,mtime) VALUES(?,?,?,?,?,?)",
                                (s["id"], name, *obj, int(time.time())))
                self.event(user, "创建", name)
        return self.open(path, os.O_RDWR)

    def open(self, path, flags):
        write = bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_TRUNC))
        _, s, _, f = self.lookup(path, write)
        require(f, errno.ENOENT)
        folder = storage.objects(self.root, storage.pool(self.db, s["pool"]))
        source = (folder / f["blob"]).open("rb")
        if write:
            with source:
                stream = tempfile.TemporaryFile(dir=folder)
                if not flags & os.O_TRUNC:
                    shutil.copyfileobj(source, stream)
                    stream.flush()
        else:
            stream = source
        fh = next(self.numbers)
        self.handles[fh] = Handle(path, f, stream, write, bool(flags & os.O_TRUNC))
        return fh

    def checked(self, fh, write=False):
        h = self.handles.get(fh)
        require(h and (not write or h.writable), errno.EBADF)
        user, s, name, row = self.lookup(h.path, write)
        require(row and row["id"] == h.row["id"] and row["blob"] == h.row["blob"],
                errno.ESTALE)
        return h, user, s, name

    def read(self, path, size, offset, fh):
        h, *_ = self.checked(fh)
        h.stream.seek(offset)
        return h.stream.read(size)

    def write(self, path, data, offset, fh):
        h, _, s, _ = self.checked(fh, True)
        require(offset + len(data) <= MAX_FILE, errno.EFBIG)
        storage.check_quota(self.db, storage.pool(self.db, s["pool"]),
                            offset + len(data) - h.row["size"])
        h.stream.seek(offset)
        n = h.stream.write(data)
        h.stream.flush()
        h.dirty = True
        return n

    def truncate(self, path, length, fh=None):
        require(0 <= length <= MAX_FILE, errno.EFBIG)
        if fh is None:
            fd = self.open(path, os.O_RDWR)
            try:
                self.truncate(path, length, fd)
                return self.flush(path, fd)
            finally:
                self.release(path, fd)
        h, *_ = self.checked(fh, True)
        h.stream.truncate(length)
        h.dirty = True
        return 0

    def flush(self, path, fh):
        if not self.handles[fh].dirty:
            return 0
        with self.transaction():
            h, user, s, name = self.checked(fh, True)
            p = storage.pool(self.db, s["pool"])
            storage.check_quota(self.db, p, h.stream.seek(0, 2))
            h.stream.seek(0)
            with storage.store(self.root, p, h.stream) as obj:
                self.db.execute("UPDATE files SET blob=?,size=?,sha=?,mtime=? WHERE id=?",
                                (*obj, int(time.time()), h.row["id"]))
                self.event(user, "写入", name)
                row = self.db.execute("SELECT * FROM files WHERE id=?", (h.row["id"],)).fetchone()
        h.row = row
        h.dirty = False
        return 0

    def fsync(self, path, datasync, fh):
        return self.flush(path, fh)

    def release(self, path, fh):
        # FUSE flush reports errors to close(2). Never retry a refused write on release.
        self.handles.pop(fh).stream.close()
        return 0

    def unlink(self, path):
        with self.transaction():
            user, _, name, f = self.lookup(path, True)
            require(f, errno.ENOENT)
            self.db.execute("UPDATE files SET deleted=1,mtime=? WHERE id=?", (int(time.time()), f["id"]))
            self.event(user, "移至回收站", name)
        return 0

    def rename(self, old, new):
        with self.transaction():
            user, src, _, f = self.lookup(old, True)
            _, dst, name, target = self.lookup(new, True)
            require(f, errno.ENOENT)
            require(src["id"] == dst["id"], errno.EXDEV)
            require(not target or target["id"] == f["id"], errno.EEXIST)
            self.db.execute("UPDATE files SET name=?,mtime=? WHERE id=?", (name, int(time.time()), f["id"]))
            self.event(user, "重命名", name)
        for h in self.handles.values():
            if h.path == old:
                h.path = new
        return 0

    def utimens(self, path, times=None):
        self.resolve(path, True)
        return 0


def main():
    if storage.demo():
        raise SystemExit("演示模式禁用 FUSE 和 Samba 网关")
    import pwd
    import grp
    from fuse import FUSE, Operations, fuse_get_context, FuseOSError

    def identity():
        uid = fuse_get_context()[0]
        try:
            account = pwd.getpwuid(uid)
            if uid != 0 and account.pw_gid != grp.getgrnam("yc-smb").gr_gid:
                raise FuseOSError(errno.EACCES)
            return account.pw_name, uid
        except KeyError:
            raise FuseOSError(errno.EACCES)

    class Mount(Gateway, Operations):
        def __call__(self, op, *args):
            try:
                return super().__call__(op, *args)
            except Conflict:
                raise FuseOSError(errno.ENOSPC)
            except (HTTPException, sqlite3.Error):
                raise FuseOSError(errno.EIO)

    fs = Mount(os.environ.get("NAS_DATA", "/var/lib/yucun"), identity)
    FUSE(fs, "/srv/yucun", foreground=True, nothreads=True, allow_other=True,
         direct_io=True, attr_timeout=0, entry_timeout=0, negative_timeout=0, fsname="yucun")


if __name__ == "__main__":
    main()

