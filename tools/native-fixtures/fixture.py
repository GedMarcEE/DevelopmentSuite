#!/usr/bin/env python3
"""Run an isolated service fixture for an optional native verification command."""

import argparse
import base64
import json
import os
import platform
import secrets
import select
import signal
import smtplib
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

LOOPBACK = "127.0.0.1"
PAYLOAD = "guiced-native-fixture"
IMAGES = {
    "postgres": "postgres:17@sha256:97fb53376be3e4fb1a8a61421daa69dcc3bf2fa39bda3259f5245f9a455af1a9",
    "redis": "redis:7-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe",
    "rabbitmq": "rabbitmq:4-management@sha256:753099a19b577c322117f793f864b3129cbba96d40317221a69d73976e3c843c",
    "kafka": "apache/kafka:4.2.2@sha256:1213eb3943d551e5ed1fca7a4e109001cee35770b66a02a0c37a8964efe09b69",
    "ldap": "osixia/openldap:2.6.15@sha256:b804ae8b3f3e50be7315916e929ad7b21897a2f7eb3a482096967f509c61d264",
    "oidc": "quay.io/keycloak/keycloak:26.8.1@sha256:3f3c5f8e03c614774b4bd9173b88391fefa4153bfc010d8012d59ad825377332",
    "consul": "hashicorp/consul:1.21@sha256:6126c30072690cb3173a450ff5bde120c3a01e11c9dccab83b1b2314d4c828bd",
    "smtp": "axllent/mailpit:v1.33.1@sha256:aef2aacc11f075ec0fb6874275ee4a421e688e11a96ebb296134d1735c7761ce",
}
HTTP = build_opener(ProxyHandler({}))


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def docker(*args, data=None, timeout=15, check_result=True):
    try:
        result = subprocess.run(
            ("docker", *args), input=data, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Docker {args[0]} timed out") from None
    if check_result and result.returncode:
        raise RuntimeError(f"Docker {args[0]} exited with status {result.returncode}")
    return result


def stop_process(process):
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        pass
    # The leader can exit while its subprocesses still hold the fixture open.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=3)


def ready(description, action, timeout=90):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return action()
        except (RuntimeError, OSError, URLError, subprocess.TimeoutExpired, ValueError):
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Timed out waiting for {description}") from None
            time.sleep(0.5)


def web(url, method="GET", data=None, headers=None):
    if isinstance(data, (dict, list)):
        data = json.dumps(data).encode()
        headers = {"Content-Type": "application/json", **(headers or {})}
    request = Request(url, data=data, headers=headers or {}, method=method)
    with HTTP.open(request, timeout=5) as response:
        return response.read()


def json_response(*args, **kwargs):
    return json.loads(web(*args, **kwargs))


class Session:
    def __init__(self, kind, workdir, redirect):
        self.kind = kind
        self.workdir = workdir
        self.redirect = redirect
        self.id = secrets.token_hex(6)
        self.name = f"guiced-native-{kind}-{self.id}"
        self.password = secrets.token_urlsafe(24)
        self.env = {"FIXTURE_KIND": kind, "FIXTURE_ID": self.id}
        self.ports = {}
        self.volumes = set()
        self.container = False
        self.process = None

    def create(self, *ports, environment=None, args=(), entrypoint=None):
        options = []
        for port in ports:
            options.extend(("--publish", f"{LOOPBACK}::{port}"))
        for key, value in (environment or {}).items():
            options.extend(("--env", f"{key}={value}"))
        if entrypoint:
            options.extend(("--entrypoint", entrypoint))
        self.container = True
        docker("create", "--name", self.name, "--label", f"org.guicedee.native-fixture={self.id}",
               *options, IMAGES[self.kind], *args, timeout=240)
        mounts = json.loads(docker("inspect", "--format", "{{json .Mounts}}", self.name).stdout)
        self.volumes = {mount["Name"] for mount in mounts or [] if mount["Type"] == "volume"}

    def start(self, *ports):
        docker("start", self.name)
        for port in ports:
            address = docker("port", self.name, f"{port}/tcp").stdout.strip()
            host, public_port = address.rsplit(":", 1)
            check(host == LOOPBACK, "Expected one loopback-only port mapping")
            self.ports[port] = int(public_port)

    def address(self, port):
        return f"{LOOPBACK}:{self.ports[port]}"

    def publish(self, port, protocol):
        self.env.update(FIXTURE_HOST=LOOPBACK, FIXTURE_PORT=str(self.ports[port]),
                        FIXTURE_URL=f"{protocol}://{self.address(port)}")

    def inside(self, *args, data=None, timeout=15, check_result=True):
        interactive = ("--interactive",) if data is not None else ()
        return docker("exec", *interactive, self.name, *args, data=data, timeout=timeout,
                      check_result=check_result)

    def close(self):
        if self.process:
            stop_process(self.process)
            check(self.process.poll() is not None, "Serial relay still running after cleanup")
        if self.container:
            docker("rm", "--force", "--volumes", self.name, check_result=False)
            names = docker("ps", "--all", "--filter", f"label=org.guicedee.native-fixture={self.id}",
                           "--format", "{{.Names}}").stdout.splitlines()
            volumes = set(docker("volume", "ls", "--quiet").stdout.splitlines()) if self.volumes else set()
            check(not names and not self.volumes & volumes, "Container or anonymous volume remains")


def postgres(session):
    schema = f"fixture_{session.id}"
    database = schema
    user = "fixture"
    session.create(5432, environment={"POSTGRES_DB": database, "POSTGRES_USER": user,
                                      "POSTGRES_PASSWORD": session.password})
    session.start(5432)
    session.publish(5432, "postgresql")
    url = f"{session.env['FIXTURE_URL']}/{database}"
    session.env.update(FIXTURE_URL=url, FIXTURE_USER=user, FIXTURE_PASSWORD=session.password,
                       FIXTURE_DATABASE=database, FIXTURE_SCHEMA=schema, DB_URL=f"jdbc:{url}",
                       DB_USER=user, DB_PASSWORD=session.password, KOTLIN_DB_URL=f"jdbc:{url}",
                       KOTLIN_DB_USER=user, KOTLIN_DB_PASSWORD=session.password,
                       EA_POSTGRES_URL=url, EA_POSTGRES_USER=user, EA_POSTGRES_PASSWORD=session.password,
                       AM_POSTGRES_URL=url, AM_POSTGRES_USER=user, AM_POSTGRES_PASSWORD=session.password)
    psql = ("env", f"PGPASSWORD={session.password}", "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
            "-h", LOOPBACK, "-U", user, "-d", database)
    ready("PostgreSQL authenticated query", lambda: session.inside(*psql, "-c", "SELECT 1"))
    sql = (f"CREATE SCHEMA {schema}; BEGIN; CREATE TABLE {schema}.probe (value text); "
           f"INSERT INTO {schema}.probe VALUES ('{PAYLOAD}'); SELECT value FROM {schema}.probe; "
           f"ROLLBACK; SELECT to_regclass('{schema}.probe') IS NULL;")
    output = session.inside(*psql, "-c", sql).stdout.splitlines()
    check(PAYLOAD in output and output[-1] == "t", "PostgreSQL payload or rollback assertion failed")
    return "Authenticated INSERT/SELECT returned the fixture payload and rollback removed the table"


def redis(session):
    session.create(6379, args=("redis-server", "--save", "", "--appendonly", "no"))
    session.start(6379)
    session.publish(6379, "redis")
    session.env.update(REDIS_HOST=LOOPBACK, REDIS_PORT=session.env["FIXTURE_PORT"],
                       REDIS_URL=f"{session.env['FIXTURE_URL']}/0")
    cli = ("redis-cli", "--raw")
    ready("Redis PING", lambda: check(session.inside(*cli, "PING").stdout.strip() == "PONG",
                                     "Redis did not return PONG"))
    key = session.name
    session.inside(*cli, "SETEX", key, "60", PAYLOAD)
    output = session.inside(*cli, "GET", key).stdout.strip()
    ttl = int(session.inside(*cli, "TTL", key).stdout)
    session.inside(*cli, "DEL", key)
    check(output == PAYLOAD and 0 < ttl <= 60, "Redis payload or TTL assertion failed")
    return "Redis returned the fixture value and a positive TTL"


def rabbitmq(session):
    user = "fixture"
    session.create(5672, 15672, environment={"RABBITMQ_DEFAULT_USER": user,
                                             "RABBITMQ_DEFAULT_PASS": session.password})
    session.start(5672, 15672)
    session.publish(5672, "amqp")
    session.env.update(FIXTURE_USER=user, FIXTURE_PASSWORD=session.password,
                       RABBITMQ_KOTLIN_RABBIT_HOST=LOOPBACK,
                       RABBITMQ_KOTLIN_RABBIT_PORT=session.env["FIXTURE_PORT"],
                       RABBITMQ_KOTLIN_RABBIT_USER=user,
                       RABBITMQ_KOTLIN_RABBIT_PASSWORD=session.password,
                       RABBITMQ_EXAMPLE_CONNECTION_HOST=LOOPBACK,
                       RABBITMQ_EXAMPLE_CONNECTION_PORT=session.env["FIXTURE_PORT"],
                       RABBITMQ_EXAMPLE_CONNECTION_USER=user,
                       RABBITMQ_EXAMPLE_CONNECTION_PASSWORD=session.password)
    api = f"http://{session.address(15672)}/api"
    authorization = base64.b64encode(f"{user}:{session.password}".encode()).decode()
    headers = {"Authorization": f"Basic {authorization}"}
    ready("RabbitMQ management authentication", lambda: web(f"{api}/overview", headers=headers))
    queue = f"{api}/queues/%2F/{session.name}"
    web(queue, "PUT", {"durable": True, "auto_delete": False}, headers)
    receipt = json_response(f"{api}/exchanges/%2F/amq.default/publish", "POST",
                            {"properties": {}, "routing_key": session.name, "payload": PAYLOAD,
                             "payload_encoding": "string"}, headers)
    messages = json_response(f"{queue}/get", "POST", {"count": 1, "ackmode": "ack_requeue_false",
                                                     "encoding": "auto"}, headers)
    check(receipt["routed"] and [message["payload"] for message in messages] == [PAYLOAD],
          "RabbitMQ routing or acknowledgement assertion failed")
    web(queue, "DELETE", headers=headers)
    return "RabbitMQ routed the fixture message and acknowledged it from an isolated queue"


def kafka(session):
    # Docker owns the host port; let the container learn it before starting Kafka.
    startup = ('while [ ! -s /tmp/fixture-listener ]; do sleep 1; done; '
               'export KAFKA_ADVERTISED_LISTENERS; '
               'KAFKA_ADVERTISED_LISTENERS="INTERNAL://127.0.0.1:19092,'
               'EXTERNAL://$(cat /tmp/fixture-listener)"; exec /etc/kafka/docker/run')
    session.create(9092, entrypoint="/bin/sh", args=("-ec", startup), environment={
        "KAFKA_NODE_ID": "1", "KAFKA_PROCESS_ROLES": "broker,controller",
        "KAFKA_CONTROLLER_QUORUM_VOTERS": "1@127.0.0.1:9093",
        "KAFKA_CONTROLLER_LISTENER_NAMES": "CONTROLLER",
        "KAFKA_INTER_BROKER_LISTENER_NAME": "INTERNAL",
        "KAFKA_LISTENERS": "INTERNAL://:19092,EXTERNAL://:9092,CONTROLLER://:9093",
        "KAFKA_LISTENER_SECURITY_PROTOCOL_MAP": "INTERNAL:PLAINTEXT,EXTERNAL:PLAINTEXT,CONTROLLER:PLAINTEXT",
        "KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR": "1", "KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS": "0",
        "KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR": "1",
        "KAFKA_TRANSACTION_STATE_LOG_MIN_ISR": "1",
        "KAFKA_HEAP_OPTS": "-Xms128m -Xmx384m",
    })
    session.start(9092)
    session.publish(9092, "kafka")
    session.inside("sh", "-ec", "cat >/tmp/fixture-listener.tmp; mv /tmp/fixture-listener.tmp /tmp/fixture-listener",
                   data=session.address(9092))
    session.env.update(KAFKA_KOTLIN_KAFKA_BOOTSTRAP_SERVERS=session.address(9092),
                       KAFKA_EXAMPLE_CONNECTION_BOOTSTRAP_SERVERS=session.address(9092))
    bootstrap = ("--bootstrap-server", "127.0.0.1:19092")
    bin_dir = "/opt/kafka/bin/"
    ready("Kafka metadata", lambda: session.inside(bin_dir + "kafka-topics.sh", *bootstrap, "--list"))
    session.inside(bin_dir + "kafka-topics.sh", *bootstrap, "--create", "--topic", session.name,
                   "--partitions", "1", "--replication-factor", "1")
    session.inside(bin_dir + "kafka-console-producer.sh", *bootstrap, "--topic", session.name,
                   data=f"{PAYLOAD}\n")
    message = session.inside(bin_dir + "kafka-console-consumer.sh", *bootstrap, "--topic", session.name,
                             "--from-beginning", "--max-messages", "1", "--timeout-ms", "10000")
    check(message.stdout.strip() == PAYLOAD, "Kafka payload assertion failed")
    return "Kafka produced and consumed the fixture message on an isolated topic"


def ldap_password_hash(password):
    result = subprocess.run(("openssl", "passwd", "-6", "-stdin"), input=f"{password}\n",
                            capture_output=True, text=True, timeout=5, check=False)
    crypt_hash = result.stdout.strip()
    check(result.returncode == 0 and crypt_hash.startswith("$6$"), "OpenSSL password hash failed")
    return "{CRYPT}" + crypt_hash


def ldap(session):
    base = "dc=example,dc=com"
    root = f"cn=admin,{base}"
    user = f"uid=fixture,ou=users,{base}"
    manager_password = secrets.token_urlsafe(24)
    bootstrap_hash = ldap_password_hash(manager_password)
    user_hash = ldap_password_hash(session.password)
    session.create(3890, environment={"OPENLDAP_BOOTSTRAP_SUFFIX": base,
                                      "OPENLDAP_BOOTSTRAP_CONFIG_ROOT_PASSWORD_HASHED": bootstrap_hash,
                                      "OPENLDAP_BOOTSTRAP_DATA_ROOT_PASSWORD_HASHED": bootstrap_hash,
                                      "OPENLDAP_BOOTSTRAP_DATA_TREE": "true"})
    session.start(3890)
    session.publish(3890, "ldap")
    session.env.update(LDAP_URL=session.env["FIXTURE_URL"], FIXTURE_USER="fixture",
                       FIXTURE_PASSWORD=session.password, FIXTURE_LDAP_DN=user)
    connection = ("-x", "-H", "ldap://127.0.0.1:3890")
    root_auth = ("-D", root, "-w", manager_password)
    ready("LDAP manager bind", lambda: session.inside("ldapwhoami", *connection, *root_auth))
    ldif = (f"dn: {user}\nobjectClass: inetOrgPerson\nuid: fixture\ncn: {PAYLOAD}\n"
            f"sn: Fixture\nuserPassword: {user_hash}\n")
    session.inside("ldapadd", *connection, *root_auth, data=ldif)
    output = session.inside("ldapsearch", *connection, "-D", user, "-w", session.password,
                            "-b", user, "-s", "base", "cn").stdout
    rejection = session.inside("ldapwhoami", *connection, "-D", user, "-w", "invalid",
                               check_result=False)
    check(f"cn: {PAYLOAD}" in output.splitlines() and rejection.returncode == 49,
          "LDAP identity or invalid-password assertion failed")
    return "LDAP found the seeded user through a simple bind and rejected an invalid password"


def oidc(session):
    client_secret = secrets.token_urlsafe(24)
    import_dir = session.workdir / "import"
    import_dir.mkdir()
    (import_dir / "fixture-realm.json").write_text(json.dumps({
        "realm": "fixture",
        "enabled": True,
        "sslRequired": "none",
        "clients": [{"clientId": "fixture", "secret": client_secret, "enabled": True,
                     "redirectUris": [session.redirect], "standardFlowEnabled": True,
                     "directAccessGrantsEnabled": True}],
        "users": [{"username": "fixture", "firstName": "Native", "lastName": "Fixture",
                   "email": "fixture@example.test", "emailVerified": True, "enabled": True,
                   "credentials": [{"type": "password", "value": session.password, "temporary": False}]}],
    }), encoding="utf-8")
    session.create(8080, args=("start-dev", "--import-realm"),
                   environment={"JAVA_OPTS_KC_HEAP": "-Xms128m -Xmx384m"})
    docker("cp", str(import_dir), f"{session.name}:/opt/keycloak/data/")
    session.start(8080)
    session.publish(8080, "http")
    issuer = f"{session.env['FIXTURE_URL']}/realms/fixture"
    session.env.update(FIXTURE_URL=issuer, FIXTURE_USER="fixture", FIXTURE_PASSWORD=session.password,
                       OAUTH2_SITE=issuer, OAUTH2_CLIENT_ID="fixture", OAUTH2_CLIENT_SECRET=client_secret,
                       OAUTH2_REDIRECT_URI=session.redirect)
    discovery = ready("OIDC discovery", lambda: json_response(f"{issuer}/.well-known/openid-configuration"))
    check(discovery["issuer"] == issuer, "OIDC advertised issuer differs from the allocated endpoint")
    form = urlencode({"grant_type": "password", "username": "fixture", "password": session.password,
                      "client_id": "fixture", "client_secret": client_secret, "scope": "openid profile"}).encode()
    tokens = json_response(discovery["token_endpoint"], "POST", form,
                           {"Content-Type": "application/x-www-form-urlencoded"})
    profile = json_response(discovery["userinfo_endpoint"],
                            headers={"Authorization": f"Bearer {tokens['access_token']}"})
    check(profile["preferred_username"] == "fixture" and
          json_response(discovery["jwks_uri"])["keys"], "OIDC identity or JWKS assertion failed")
    return "OIDC discovery, JWKS, token issuance and userinfo returned the seeded identity"


def consul(session):
    session.create(8500, args=("agent", "-dev", "-client=0.0.0.0"))
    session.start(8500)
    session.publish(8500, "http")
    session.env.update(CONSUL_HOST=LOOPBACK, CONSUL_PORT=session.env["FIXTURE_PORT"],
                       SERVICE_RESOLVER_EXAMPLE_CONSUL_HOST=LOOPBACK,
                       SERVICE_RESOLVER_EXAMPLE_CONSUL_PORT=session.env["FIXTURE_PORT"])
    api = f"{session.env['FIXTURE_URL']}/v1"
    ready("Consul leader", lambda: check(bool(json_response(f"{api}/status/leader")),
                                        "Consul leader election is incomplete"))
    web(f"{api}/agent/service/register", "PUT", {"Name": PAYLOAD, "ID": session.name,
                                                 "Address": LOOPBACK, "Port": 12345})
    def registered():
        matches = json_response(f"{api}/health/service/{PAYLOAD}")
        check([match["Service"]["ID"] for match in matches] == [session.name],
              "Consul did not return the registered service")

    ready("Consul service registration", registered, timeout=10)
    web(f"{api}/agent/service/deregister/{session.name}", "PUT")
    return "Consul returned the registered service and accepted its deregistration"


def smtp(session):
    session.create(1025, 8025)
    session.start(1025, 8025)
    session.publish(1025, "smtp")
    session.env.update(MAIL_KOTLIN_MAIL_HOSTNAME=LOOPBACK, MAIL_KOTLIN_MAIL_PORT=session.env["FIXTURE_PORT"],
                       MAIL_DEFAULT_HOSTNAME=LOOPBACK, MAIL_DEFAULT_PORT=session.env["FIXTURE_PORT"],
                       FIXTURE_SMTP_HTTP_URL=f"http://{session.address(8025)}")
    api = f"{session.env['FIXTURE_SMTP_HTTP_URL']}/api/v1/messages"
    ready("Mailpit inbox", lambda: json_response(api))
    message = EmailMessage()
    message["From"] = "sender@example.test"
    message["To"] = "recipient@example.test"
    message["Subject"] = f"{PAYLOAD}-{session.id}"
    message.set_content(PAYLOAD)
    with smtplib.SMTP(LOOPBACK, session.ports[1025], timeout=5) as client:
        check(not client.send_message(message), "SMTP rejected a fixture recipient")

    def accepted():
        matches = json_response(api)["messages"]
        check(any(item["Subject"] == message["Subject"] for item in matches),
              "SMTP fixture message is missing")

    ready("SMTP delivery to the local sink", accepted, timeout=10)
    web(api, "DELETE")
    return "SMTP accepted the fixture message and Mailpit reported the expected subject"


def serial(session):
    left, right = [session.workdir / name for name in ("serial-a", "serial-b")]
    session.process = subprocess.Popen(
        ("socat", f"PTY,raw,echo=0,link={left}", f"PTY,raw,echo=0,link={right}"),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
    )
    ready("serial pseudoterminals", lambda: check(left.exists() and right.exists(),
                                                  "Serial relay has no two endpoints"), timeout=10)
    for source, target in ((left, right), (right, left)):
        first = os.open(source, os.O_RDWR | os.O_NOCTTY)
        try:
            second = os.open(target, os.O_RDWR | os.O_NOCTTY)
            try:
                os.write(first, PAYLOAD.encode())
                inputs, _, _ = select.select([second], [], [], 5)
                check(inputs and os.read(second, len(PAYLOAD)) == PAYLOAD.encode(),
                      "Serial pseudoterminal payload assertion failed")
            finally:
                os.close(second)
        finally:
            os.close(first)
    session.env.update(FIXTURE_SERIAL_PORT=str(left), FIXTURE_SERIAL_PEER=str(right),
                       CERIAL_PORT_1_DEVICE=str(left))
    return "The pseudoterminal pair relayed the fixture payload in both directions"


FIXTURES = {function.__name__: function for function in
            (postgres, redis, rabbitmq, kafka, ldap, oidc, consul, smtp, serial)}


def interrupt(signum, frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True, help="directory for fixture.json")
    parser.add_argument("--timeout", type=int, default=180, help="child command timeout in seconds")
    parser.add_argument("--redirect-uri", default="http://127.0.0.1:8080/callback", help="OIDC loopback callback")
    parser.add_argument("fixture", choices=FIXTURES)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    callback = urlsplit(args.redirect_uri)
    if callback.scheme != "http" or callback.hostname not in {LOOPBACK, "localhost"}:
        parser.error("--redirect-uri must be an HTTP loopback callback")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    args.evidence.mkdir(parents=True, exist_ok=True)
    report = {
        "fixture": args.fixture, "image": IMAGES.get(args.fixture), "host": platform.platform(),
        "python": platform.python_version(), "started": datetime.now(timezone.utc).isoformat(),
        "ready": False, "cleanup": False,
        "child_exit": None,
    }
    signal.signal(signal.SIGTERM, interrupt)
    exit_code = 0
    session = None
    try:
        with tempfile.TemporaryDirectory(prefix="guiced-native-fixture-") as workdir:
            session = Session(args.fixture, Path(workdir), args.redirect_uri)
            report["id"] = session.id
            try:
                if args.fixture in IMAGES:
                    report["tool"] = docker("version", "--format", "{{.Server.Version}}").stdout.strip()
                else:
                    socat = subprocess.run(("socat", "-V"), capture_output=True, text=True,
                                           timeout=5, check=False)
                    check(socat.returncode == 0, "socat version command failed")
                    report["tool"] = socat.stdout.splitlines()[1]
                report["assertion"] = FIXTURES[args.fixture](session)
                for port in session.ports.values():
                    with socket.create_connection((LOOPBACK, port), timeout=5):
                        pass
                report.update(ready=True, ports=session.ports, exported=sorted(session.env))
                print(f"FIXTURE_READY {args.fixture} {session.id}", flush=True)
                if command:
                    child = subprocess.Popen(command, env=os.environ | session.env, start_new_session=True)
                    try:
                        exit_code = child.wait(timeout=args.timeout)
                        if exit_code < 0:
                            exit_code = 128 - exit_code
                        report["child_exit"] = exit_code
                    except subprocess.TimeoutExpired:
                        report["child_timed_out"] = True
                        print("Fixture command timed out", file=sys.stderr)
                        exit_code = 124
                    finally:
                        stop_process(child)
            finally:
                session.close()
                report["cleanup"] = True
    except KeyboardInterrupt:
        exit_code = 130
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        exit_code = 1
        report["error"] = str(error)
        print(error, file=sys.stderr)
    finally:
        if session and session.workdir.exists():
            report["cleanup"] = False
        report["finished"] = datetime.now(timezone.utc).isoformat()
        (args.evidence / "fixture.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if report["cleanup"]:
        print(f"FIXTURE_CLEANED {args.fixture} {report['id']}", flush=True)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
