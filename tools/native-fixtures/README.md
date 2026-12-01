# Disposable native verification fixtures

The fixtures use the [DevSuite source candidate](../../docs/native-image/candidate.json) and the workloads listed in the [coverage ledger](../../docs/native-image/coverage.tsv). Use Linux x86-64, Python 3.9 or later, and a local Docker daemon for containers or `socat` for serial simulation. The LDAP fixture also needs the `openssl` command. The [hosted check](../../.github/workflows/native-fixtures.yml) uses Ubuntu 24.04 x86-64. Container images are pinned by digest in [fixture.py](fixture.py).

From the DevSuite root, run the self-check for a fixture or wrap a verification command in its lifetime. The evidence directory belongs to a single invocation.

```sh
python3 tools/native-fixtures/fixture.py --evidence /tmp/fixture-redis redis
python3 tools/native-fixtures/fixture.py --evidence /tmp/fixture-entity --timeout 120 postgres -- \
  /path/to/entityassist --postgres
python3 tools/native-fixtures/fixture.py --evidence /tmp/fixture-auth \
  --redirect-uri http://127.0.0.1:18080/callback oidc -- /path/to/oauth-example
```

Each container publishes only on `127.0.0.1` with Docker-assigned ports. Use the endpoint and generated credentials passed to the child process. The listener, database, queue, topic and device paths are isolated per invocation. PostgreSQL, RabbitMQ, LDAP and OIDC credentials are generated for the invocation. Redis, Consul and SMTP use their local test protocol over loopback. When wrapping an HTTP example, set its listener or callback independently. Configure the OIDC callback as needed before the fixture name.

The runner emits `FIXTURE_READY` after the protocol assertions and loopback checks. `fixture.json` records the image, tool version, fixture ID, assertions, published ports, exported variable names, child exit and cleanup. It contains no generated secret values. A child timeout returns 124. Child failures retain their exit code, and interrupted, failed and timed-out runs remove their containers, anonymous volumes, serial processes and temporary paths. A cleanup failure returns a failure status. Logs emitted by the child are the child's responsibility.

## Fixture and consumer inventory

| Command | Workloads | Startup and expected payload | Child configuration |
| --- | --- | --- | --- |
| `postgres` | Guiced Persistence/Basic and Kotlin, Entity Assist Reactive and Activity Master Native. | Authenticate, create an isolated database and schema, write and read `guiced-native-fixture` and verify rollback removes the test table. | `FIXTURE_URL`, `FIXTURE_USER`, `FIXTURE_PASSWORD`, `FIXTURE_DATABASE`, `FIXTURE_SCHEMA`. Also sets `DB_*`, `KOTLIN_DB_*`, `EA_POSTGRES_*` and `AM_POSTGRES_*`. |
| `redis` | Persistence/Redis standalone. | `PING` returns `PONG`. A unique key returns the fixture payload and a positive TTL before deletion. | `REDIS_HOST`, `REDIS_PORT`, `REDIS_URL`. |
| `rabbitmq` | RabbitMQ/Basic and Kotlin, plus the planned JWebMP RabbitMQ example. | Authenticate to the broker API, publish to an isolated durable queue, fetch the payload with acknowledgement, and delete the queue. | `FIXTURE_URL`, `FIXTURE_USER`, `FIXTURE_PASSWORD`, and the Basic and Kotlin connection-specific `RABBITMQ_*` variables. |
| `kafka` | Kafka/Basic and Kotlin. | Wait for broker metadata, then produce and consume the fixture payload on an isolated topic. The broker advertises the allocated loopback port to host clients. | `FIXTURE_HOST`, `FIXTURE_PORT`, `KAFKA_EXAMPLE_CONNECTION_BOOTSTRAP_SERVERS`, `KAFKA_KOTLIN_KAFKA_BOOTSTRAP_SERVERS`. |
| `ldap` | Auth/LDAP. | Bind as the directory manager, seed `uid=fixture,ou=users,dc=example,dc=com`, bind as the test user and read the expected CN. A wrong password receives LDAP 49. | `LDAP_URL`, `FIXTURE_USER`, `FIXTURE_PASSWORD`, `FIXTURE_LDAP_DN`. |
| `oidc` | Auth/OAuth2 and local OIDC consumers. | Import the isolated Keycloak realm with a test user and client, then verify discovery, signing keys, token issuance and userinfo. Application tests own the browser authorization-code flow. | `OAUTH2_SITE`, `OAUTH2_CLIENT_ID`, `OAUTH2_CLIENT_SECRET`, `OAUTH2_REDIRECT_URI`, `FIXTURE_USER`, `FIXTURE_PASSWORD`. |
| `consul` | ServiceDiscovery/Consul, service registry and Consul resolver. | Wait for leader election, register the test service, query its unique ID and deregister it. | `CONSUL_HOST`, `CONSUL_PORT`, `SERVICE_RESOLVER_EXAMPLE_CONSUL_HOST`, `SERVICE_RESOLVER_EXAMPLE_CONSUL_PORT`. |
| `smtp` | MailClient/Basic and Kotlin, Activity Master Mail. | Submit a message over SMTP with reserved `example.test` addresses, assert its unique subject through Mailpit, and clear the inbox. | `FIXTURE_HOST`, `FIXTURE_PORT`, `FIXTURE_SMTP_HTTP_URL` and Basic and Kotlin `MAIL_*` connection variables. |
| `serial` | Cerial/Basic and the Cerial serial transport components. | Open a `socat` PTY pair in raw mode and read the exact fixture payload in both directions. | `FIXTURE_SERIAL_PORT`, `FIXTURE_SERIAL_PEER`, `CERIAL_PORT_1_DEVICE`. |

Every container fixture exports `FIXTURE_HOST`, `FIXTURE_PORT` and `FIXTURE_URL` for its primary protocol, and every fixture exports `FIXTURE_KIND` and `FIXTURE_ID`. Application-specific assertions and executable hashes belong with the workload run. The RabbitMQ probe uses the management API for payload and acknowledgement checks. The Kafka image's tools verify the data path through its internal listener, and a separate probe checks the mapped loopback listener.

## Access and extended scenarios

[DevSuite #38](https://github.com/GuicedEE/DevelopmentSuite/issues/38) tracks approved disposable access for IBM MQ, Db2, SQL Server and Oracle.

| Scenario | Access and owner |
| --- | --- |
| IBM MQ | [Guiced Examples #35](https://github.com/GuicedEE/Examples/issues/35) requires an approved disposable queue manager, channel, test account and unique queue. The Guiced IBM MQ example owner must supply the entitled image or endpoint, its platform and teardown. |
| Db2 and SQL Server | [Guiced Examples #52](https://github.com/GuicedEE/Examples/issues/52) and [#54](https://github.com/GuicedEE/Examples/issues/54) own their database-specific scenarios and require confirmed use of the vendor runner image or sanctioned disposable endpoint. PostgreSQL evidence applies to PostgreSQL. |
| Oracle | [Guiced Examples #57](https://github.com/GuicedEE/Examples/issues/57) needs an approved disposable Oracle instance and schema. The Oracle Free image is a possible fixture once a runner and approved access are recorded. |
| MySQL, Cassandra and MongoDB | The delivery issues own their database-specific topology, ephemeral schema or keyspace, and engine/version evidence. [MySQL #56](https://github.com/GuicedEE/Examples/issues/56) · [Cassandra #51](https://github.com/GuicedEE/Examples/issues/51) · [MongoDB #55](https://github.com/GuicedEE/Examples/issues/55) |
| Redis TLS, Sentinel and cluster | Use separate Redis scenarios with their own certificates or multi-node topology. [Guiced Examples #58](https://github.com/GuicedEE/Examples/issues/58) |
| Physical serial I/O | The PTY pair exercises byte transport. Physical device access is needed for electrical signaling, hardware flow control or device-specific timing. The serial owners define the approved device, loopback and settings for those cases. [Cerial example #25](https://github.com/GuicedEE/Examples/issues/25) · [Activity Master Cerial #1](https://github.com/Activity-Master/CerialMaster/issues/1) |
| Commercial frontends and provider-backed workloads | Use the access owner and approved runner or sandbox documented by the relevant issue. [JWebMP licensed fixtures #61](https://github.com/JWebMP/Examples/issues/61) · [DevSuite benchmark/provider cases #26](https://github.com/GuicedEE/DevelopmentSuite/issues/26) |

Keep real service credentials in the runner secret store. The fixtures only create accounts for test traffic on their isolated local services.

To exercise normal and exceptional cleanup locally, use distinct evidence directories.

```sh
fixture_evidence=$(mktemp -d)
for kind in postgres redis rabbitmq kafka ldap oidc consul smtp serial; do
  python3 tools/native-fixtures/fixture.py --evidence "$fixture_evidence/$kind" "$kind" || break
done

python3 tools/native-fixtures/fixture.py --evidence "$fixture_evidence/failure" postgres -- sh -c 'exit 23'
# Expected exit 23 and JSON fields ready=true, cleanup=true, child_exit=23.
python3 tools/native-fixtures/fixture.py --evidence "$fixture_evidence/timeout" --timeout 1 serial -- sleep 60
# Expected exit 124 and JSON fields ready=true, cleanup=true, child_timed_out=true.
```
