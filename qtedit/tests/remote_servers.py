"""In-process FTP, SFTP and SCP servers for the remote file tests.

They serve a temporary directory with the real file system paths (the
"home directory" is that directory). The SSH server takes one password
login (USER/PASSWORD); its exec requests run in a local shell, which is
what SCP needs ("ls -la", "scp -f", "scp -t", ...).
"""
import os
import socket
import subprocess
import threading

import paramiko

USER = "tester"
PASSWORD = "secret"


# SSH --------------------------------------------------------------------------


class _SFTPHandle(paramiko.SFTPHandle):
    def stat(self):
        try:
            return paramiko.SFTPAttributes.from_stat(os.fstat(self.readfile.fileno()))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def chattr(self, attr):
        return paramiko.SFTP_OK


class _SFTPServer(paramiko.SFTPServerInterface):
    def __init__(self, server, *args, home, **kwargs):
        super().__init__(server, *args, **kwargs)
        self.home = home

    def _real(self, path):
        if not path.startswith("/"):
            path = os.path.join(self.home, path)
        return os.path.normpath(path)

    def canonicalize(self, path):
        return self._real(path)

    def list_folder(self, path):
        path = self._real(path)
        try:
            result = []
            for name in os.listdir(path):
                attr = paramiko.SFTPAttributes.from_stat(os.lstat(os.path.join(path, name)))
                attr.filename = name
                result.append(attr)
            return result
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def stat(self, path):
        try:
            return paramiko.SFTPAttributes.from_stat(os.stat(self._real(path)))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def lstat(self, path):
        try:
            return paramiko.SFTPAttributes.from_stat(os.lstat(self._real(path)))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def open(self, path, flags, attr):
        path = self._real(path)
        try:
            fd = os.open(path, flags, 0o644)
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
        if flags & os.O_WRONLY:
            mode = "ab" if flags & os.O_APPEND else "wb"
        elif flags & os.O_RDWR:
            mode = "a+b" if flags & os.O_APPEND else "r+b"
        else:
            mode = "rb"
        f = os.fdopen(fd, mode)
        handle = _SFTPHandle(flags)
        handle.filename = path
        handle.readfile = f
        handle.writefile = f
        return handle

    def remove(self, path):
        try:
            os.remove(self._real(path))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
        return paramiko.SFTP_OK

    def rename(self, oldpath, newpath):
        try:
            os.rename(self._real(oldpath), self._real(newpath))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
        return paramiko.SFTP_OK

    def mkdir(self, path, attr):
        try:
            os.mkdir(self._real(path))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
        return paramiko.SFTP_OK

    def rmdir(self, path):
        try:
            os.rmdir(self._real(path))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
        return paramiko.SFTP_OK

    def readlink(self, path):
        try:
            return os.readlink(self._real(path))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def chattr(self, path, attr):
        return paramiko.SFTP_OK


class _SSHInterface(paramiko.ServerInterface):
    def __init__(self, home):
        self.home = home

    def check_auth_password(self, username, password):
        if username == USER and password == PASSWORD:
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "password"

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else \
            paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_subsystem_request(self, channel, name):
        return super().check_channel_subsystem_request(channel, name)

    def check_channel_exec_request(self, channel, command):
        threading.Thread(target=self._exec, args=(channel, command.decode()), daemon=True).start()
        return True

    def _exec(self, channel, command):
        env = dict(os.environ, HOME=self.home)
        proc = subprocess.Popen(["/bin/sh", "-c", command], cwd=self.home, env=env,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)

        def pump_in():
            try:
                while True:
                    data = channel.recv(65536)
                    if not data:
                        break
                    proc.stdin.write(data)
                    proc.stdin.flush()
            except (OSError, ValueError):
                pass
            try:
                proc.stdin.close()
            except OSError:
                pass

        def pump_err():
            for chunk in iter(lambda: proc.stderr.read1(65536), b""):
                channel.sendall_stderr(chunk)

        threading.Thread(target=pump_in, daemon=True).start()
        err = threading.Thread(target=pump_err, daemon=True)
        err.start()
        for chunk in iter(lambda: proc.stdout.read1(65536), b""):
            channel.sendall(chunk)
        status = proc.wait()
        err.join(5)
        channel.send_exit_status(status)
        channel.close()


class SSHServer:
    """Accepts SSH connections on a free local port until stopped."""

    def __init__(self, home):
        self.home = home
        self.host_key = host_key()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.transports = []
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while True:
            try:
                client, _ = self.sock.accept()
            except OSError:
                return
            transport = paramiko.Transport(client)
            transport.add_server_key(self.host_key)
            home = self.home
            transport.set_subsystem_handler(
                "sftp", paramiko.SFTPServer,
                sftp_si=lambda server, *a, **k: _SFTPServer(server, *a, home=home, **k))
            try:
                transport.start_server(server=_SSHInterface(self.home))
            except paramiko.SSHException:
                continue
            self.transports.append(transport)

    def stop(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # wakes the accept(): no more logins
        except OSError:
            pass
        self.sock.close()
        for transport in self.transports:
            transport.close()


_host_key = None


def host_key():
    """One generated RSA key for every test server (generating is slow)."""
    global _host_key
    if _host_key is None:
        _host_key = paramiko.RSAKey.generate(2048)
    return _host_key


# FTP ---------------------------------------------------------------------------


class FTPServer:
    def __init__(self, home):
        from pyftpdlib.authorizers import DummyAuthorizer
        from pyftpdlib.handlers import FTPHandler
        from pyftpdlib.ioloop import IOLoop
        from pyftpdlib.servers import ThreadedFTPServer
        authorizer = DummyAuthorizer()
        authorizer.add_user(USER, PASSWORD, home, perm="elradfmwMT")
        handler = type("Handler", (FTPHandler,), {})
        handler.authorizer = authorizer
        handler.passive_ports = None
        handler.banner = "test ftp"
        handler.auth_failed_timeout = 0
        # pyftpdlib shares one IOLoop by default; close_all() closes it.
        self.server = ThreadedFTPServer(("127.0.0.1", 0), handler, ioloop=IOLoop())
        self.port = self.server.address[1]
        self._thread = threading.Thread(target=self.server.serve_forever,
                                        kwargs={"timeout": 0.2, "blocking": True}, daemon=True)
        self._thread.start()

    def stop(self):
        self.server.close_all()
