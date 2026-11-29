# GuicedEE Maven migration continuity

The workspace uses the approved Maven group `guiced.net`. The migration lands on each repository's default `main` or `master` branch, with DevelopmentSuite pinning the reviewed submodule commits on `master`. The `guiced-net-migration` branches preserve the review snapshot. The migration commits skip push-triggered GitHub Actions because some repositories publish packages or deploy websites on push.

## Coordinate rules

| Previous group | New group |
| --- | --- |
| `com.guicedee` | `guiced.net` |
| `com.guicedee.microprofile` | `guiced.net` |
| `com.guicedee.modules.services` | `guiced.net.services` |
| `com.guicedee.modules.services.test` | `guiced.net.services.test` |
| `com.guicedee.modules.representations` | `guiced.net.representations` |
| `com.guicedee.maven` | `guiced.net.maven` |
| `com.guicedee.examples[.*]` | `guiced.net.examples[.*]` |
| `com.guicedee.tck` | `guiced.net.tck` |
| `com.guicedee.build` | `guiced.net.build` |

The renamed release artifact IDs are `guicedee-bom` → `bom` and `guiced-telemetry` → `telemetry`. The inactive `Libraries/junit-jupiter` POM now uses `junit-jupiter` in place of its duplicate `jandex` ID. Generated projects use the existing `mail-client`, `web-services`, and `swagger-ui` artifact IDs. Maven project versions, Java packages, JPMS module names, project URLs, and downstream Maven identities are preserved. The TCK reactor and its shared harness support MicroProfile, CDI, and Jakarta suites under `guiced.net.tck`.

The BOM retains the original groups of artifacts without a producer in this checkout, including legacy JDBC persistence. Historical release records retain their original coordinates. The local review evidence in `target/guiced-net-migration/` includes the project coordinate map and the list of 21 managed-only entries retained at their prior groups.

## Parallel work

| Owner | Scope | Status |
| --- | --- | --- |
| Root | GuicedEE reactor, plugin bootstrap, runtime, wrappers, BOMs, examples, release tooling, and integrated checks | Complete |
| Websites | GuicedEE site, backend and jlink build, plus JWebMP, Activity Master, and Entity Assist sites and examples | Complete |
| Consumers | JWebMP core and plugins, Activity Master, Entity Assist, benchmarks, and both AIRules checkouts | Complete |
| TCK and plugins | Compatibility suites and harness, IntelliJ project templates and tests, and MCP reference audit | Complete |

## Verification

The Maven checks used an isolated repository seeded from the local dependency cache. Deployment and Central publishing were disabled. Verification logs are under `target/guiced-net-migration/`.

- The 129-project GuicedEE reactor validated and installed. The release inventory matched 127 installed POMs and 111 JARs under the new coordinates. All 12 flatten plugin tests and 51 Inject tests passed. The Inject example built, validated its JPMS modules, and ran its jlink launcher.
- The 74-project downstream reactor installed and its dependency trees resolved the new GuicedEE groups. The 43 benchmark harness tests passed. The linked benchmark validated its module image and returned HTTP 200 from `/ready`. The full benchmark aggregator required uncached Quarkus and formatter dependencies, so the linked smoke test used a verification reactor.
- All 28 TCK projects validated, the harness passed 3 Maven tests, and 14 Python tests passed. The CDI module path validated. Config and Health reproduced the baseline failure and skip counts. Config had 34 failures and 779 skips, and Health had 20 failures and 84 skips, with zero passes in either run. See the [TCK run summary](GuicedEE/microprofile-tck/target/runs/guiced-net-migration/summary.json).
- All 14 IntelliJ wizard tests passed. The 56 generated Kotlin Maven fixtures compiled, and generated Maven and Gradle starters built and passed their tests against the isolated repository.
- All four website Maven packages passed, as did the Entity Assist examples and the GuicedEE backend install and jlink package. The linked backend JVM validated its modules. The GuicedEE generated documentation check passed for 127 components, and Angular compiled from the newly generated sources using the existing local `node_modules` after npm stalled. Browser downloads for all four Kotlin starters passed, covering Maven and Gradle with JVM and native SDK configurations. The four downloaded projects built and passed their JVM tests. The displayed module and service coordinates resolved from the isolated repository.
- The backend native lock was refreshed from 89 resolved local runtime JARs. The three patched source revisions remain pinned. The full native image build and PowerShell verification scripts remain unverified because PowerShell is unavailable here.

## Recursive diff review

- Migrated the OAuth2/OIDC jlink smoke project's own group to `guiced.net.services.test`. Shortened the private BOM aggregator artifact ID to `bom-aggregator`.
- Corrected install examples, badges and tables for Inject, Parent, Web Services, Swagger UI, and representations. Reconciled the service catalog with the POM and JPMS names for CXF, Commons, Guice, Hazelcast, Azure Identity, JACC, IBM MQ, and RabbitMQ. The Activity Master client example now uses the group inherited by its POM.
- IntelliJ's seven optional authentication templates now generate `io.vertx:vertx-auth-*` dependencies from the imported BOM and the matching `io.vertx.auth.*` JPMS requirements. The MCP selector is disabled because that checkout has no buildable Maven artifact. The legacy external JDBC dependency still uses its established coordinate.
- The remaining old-coordinate matches are in BOM management for unbuilt artifacts, historical release and benchmark evidence, and generated snapshots such as old Waypoints IDE library descriptors and a SCRAM effective POM. Java package names, JPMS names, and GitHub Packages repository URLs continue to use their existing identifiers.
- The scan covered all 130 initialized submodule checkouts. All 15 IntelliJ wizard tests passed, including the new Maven and Gradle authentication template test. The OAuth2/OIDC fixture packaged and passed its linked JWT and DPoP smoke test. The 127-component website reference regenerated and passed the drift check. The backend native lock still represents the exact local JARs used in verification. Its full PowerShell and Docker workflow remains unverified.

The pre-existing untracked `.idea/jsonSchemas.xml` stays local. The default branches carry the source changes. Maven and website publication are outside this migration push.

## 2.7.0-SNAPSHOT development line

- The GuicedEE platform, BOMs, wrapper modules, flatten plugin, examples, website and backend, and IntelliJ templates use `2.7.0-SNAPSHOT`. Downstream builds consume the new platform version while retaining their own artifact versions. The TCK harness keeps its own fixture version and tests the new GuicedEE runtime. The old BOM entries without local producers remain pinned to their prior versions.
- **Batch Central Publishing** defaults to GitHub Packages mode on this line. It publishes the snapshot flatten plugin first, then Versioner and the BOMs, followed by the runtime and downstream snapshots. Snapshot mode packages the websites without publishing site images. The production GuicedEE website workflow and generated builds read snapshots from the public `guiced.net` repository or authenticated GitHub Packages. Its 2.6.0-era build pins are removed.
- The shared publishing workflows add the `guiced.net` upload for configured projects. All 111 platform binary JARs in the local deployment contain module descriptors. The flatten plugin remains on GitHub Packages because it lacks a descriptor required by the public server.
- The backend and its Linux jlink image use the same snapshot. `build-backend.sh` builds both from the checkout and validates the linked modules. The native PowerShell build retains its 2.6.0-specific byte lock. Use the jlink build for snapshots.
- Local Maven checks passed for the GuicedEE reactor, downstream reactor, all four website packages, the backend jlink build, and the TCK reactor. All 51 Inject tests passed and the linked Inject example ran. The 15 IntelliJ wizard tests and generated Kotlin compilation fixtures passed. The GuicedEE production Angular build and browser download checks passed, and downloaded Maven and Gradle starters built and passed their JVM tests. The website reference was regenerated for 127 components and passed the drift check.
- A file-based Maven deployment produced timestamped snapshot metadata for 128 packages. A separate consumer cache downloaded the new parent, BOM, Inject, and flatten plugin and built against them. Logs are in `target/guiced-snapshot/`. The live GitHub Packages and server deployment workflows were not run for this version bump.

## Generated project repository setup

The website's project generator and copyable build examples share the same Maven and Gradle configuration. IntelliJ generates the same public `https://maven.guiced.net/releases/` and `https://maven.guiced.net/snapshots/` endpoints with distinct version policies. Both keep authenticated GitHub Packages as a fallback and import `guiced.net:bom:2.7.0-SNAPSHOT`. The site publishes the repository guidance through `llms.txt`, `llms-full.txt`, and the developer reference.
