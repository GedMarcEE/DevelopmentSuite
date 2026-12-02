# Pinned Native Image metadata ownership

This record is scoped to the DevelopmentSuite candidate `bc2013f7dab9e2494e4901a49669deee526694fe` used for the [#24 Native Image audit](https://github.com/GuicedEE/DevelopmentSuite/issues/24). It records packaged metadata observed in the candidate smoke runtime classpath and separates that evidence from runtime workloads and Java feature registrations.

## Hosted evidence

The [hosted Native Image verification run](https://github.com/GuicedEE/DevelopmentSuite/actions/runs/46661451561) uploaded artifact `native-verification-46661451561-1`. Its `input/` directory contains `native-metadata-inventory.json`, `runtime-dependencies.txt` and `sha256.txt`. The inventory is for the candidate smoke runtime classpath: all 99 JAR digests match the hosted manifest, and 28 archives contain packaged Native Image metadata resources.

The inventory is produced by [`tools/native-verification/inventory.py`](../../tools/native-verification/inventory.py), which scans JAR entries below `META-INF/native-image/` and records each archive digest. The [hosted workflow](../../.github/workflows/native-verification.yml) also runs the metadata missing/restored control and uploads its evidence in the same artifact. The inventory describes packaged entries; it does not calculate the effective Native Image configuration assembled from all inputs.

## Packaged resource ownership

| Provider or library | Evidence in the candidate inventory |
| --- | --- |
| Guiced client and Guice | `client-2.7.0-SNAPSHOT.jar` contains two reachability metadata files under `META-INF/native-image/com.guicedee/client/`. `guice-2.7.0-SNAPSHOT.jar` contains `META-INF/native-image/com.guicedee.modules.services/guice/reachability-metadata.json`. |
| Vert.x and Netty | The Guiced Vert.x wrapper contains `META-INF/native-image/com.guicedee/vertx/reachability-metadata.json`. The observed upstream Vert.x JARs contain no `META-INF/native-image/` entries in this inventory. Netty modules contain metadata and properties; for example, `netty-common-4.2.20.Final.jar` declares build-time initialization for `io.netty.util.internal.CleanerJava25` and runtime initialization for `GlobalEventExecutor`, `ThreadLocalRandom` and lazy network holders, among other entries. |
| Jackson | `jackson-annotations-2.23.jar`, `jackson-core-3.3.0.jar` and `jackson-databind-3.3.0.jar` are present with no packaged metadata entries in this inventory. This is an observation about these JARs in this classpath snapshot, not a claim that Jackson has no Native Image configuration from other sources. |
| Hibernate | The Guiced Hibernate Core, Reactive and Validator JARs contain 11, 2 and 1 resources respectively. Core resources cover converters, strategies, model types, loggers and the legacy `dialect-overrides/reflect-config.json`. The Guiced persistence JAR adds reachability metadata for the shared reactive pool. |

These are package-level observations from the hosted inventory, not proof that the listed resources were all consumed or that unlisted resources were absent from other build inputs. In particular, the inventory's lack of entries for upstream Vert.x or Jackson does not establish their effective configuration or runtime coverage.

## Java feature registration

Packaged `META-INF/native-image/` resources and Java feature registrations are separate mechanisms. The tracked [`GuiceNativeConfiguration`](../../GuicedEE/native-image/src/main/java/com/guicedee/nativeimage/GuiceNativeConfiguration.java) interface defines the metadata-provider SPI, and [`module-info.java`](../../GuicedEE/native-image/src/main/java/module-info.java) declares that the module uses it. [`GuiceNativeFeature`](../../GuicedEE/native-image/src/main/java/com/guicedee/nativeimage/GuiceNativeFeature.java) loads providers with `ServiceLoader` during `beforeAnalysis`, calls each provider's `configure` method, and fails if it finds none. [`GuiceNativeRegistration`](../../GuicedEE/native-image/src/main/java/com/guicedee/nativeimage/GuiceNativeRegistration.java) performs programmatic reflection and interceptor registrations.

The [`native-image module documentation`](../../GuicedEE/native-image/README.md) describes the expected provider declarations through JPMS `provides` and `META-INF/services`. The feature's provider count in the Inject and REST build logs establishes that one provider was loaded in each recorded workload. Neither that count nor the JAR inventory identifies every registration's origin or proves the complete effective configuration. Native Image command options, feature implementations and externally supplied metadata can also contribute configuration; this record does not infer their contents from an absent JAR entry.

## Initial controls

The [pinned Inject and REST reference builds](reference-builds.md) are the existing runtime receipts for the frozen candidate. Inject establishes the recorded injector, interception, service and shutdown behavior. REST establishes the recorded resource discovery, injector creation, HTTP response and shutdown behavior. Those receipts apply to those workloads and do not establish general Jackson or Hibernate support.

The hosted artifact also contains the [metadata missing/restored control evidence](https://github.com/GuicedEE/DevelopmentSuite/actions/runs/46661451561). The control deliberately omits the exact `Pair#getKey()` reflection registration and expects exit 172 with `MissingReflectionRegistrationError`; the restored control expects the lookup marker and exit 0. The tracked [`check-metadata.sh`](../../tools/native-verification/control/check-metadata.sh), [`metadata.json`](../../tools/native-verification/control/metadata.json) and [verification workflow](../../.github/workflows/native-verification.yml) show how these cases are constructed and run. This demonstrates that the tested exact reflection registration changes that one control's outcome; it does not measure general metadata ownership or provider-library workload compatibility.

The initial controls left two workload checks open. The December 2 results below record their outcomes.

- **Jackson serialization:** build and run a representative candidate Native Image workload that serializes and reads application data with the pinned Jackson modules, and assert the expected JSON result.
- **Hibernate persistence:** build and run a representative native persistence workload against a disposable supported database, exercising the selected Hibernate Core/Reactive/Validator path, entity mapping, persistence operations and shutdown. Record any provider or driver metadata and initialization requirements exposed by the workload.

## December 2 workload verification

The shared builder packaged and launched the non-HTTP Inject and HTTP REST examples from a fresh Maven repository on Linux x86-64 with GraalVM CE 25.0.5.1 and Maven 4.0.0-rc-7. Inject exercised startup, interception and shutdown. Its explicit scan-mode control exited 1. REST returned HTTP 200 and `Hello, World!` on a runtime-assigned loopback port, then closed its listener. Both executable archives, dependency manifests, commands, assertions and cleanup logs are in the hosted artifact. [Verification run](https://github.com/GuicedEE/DevelopmentSuite/actions/runs/46969199854) · [Download the artifact](https://github.com/GuicedEE/DevelopmentSuite/actions/runs/46969199854/artifacts/15654699188)

The `Representations/Formats` JVM agent trace recorded the contact constructor and the `name` and `email` fields. On the native build, the Formats module's own metadata supplies that access. Jackson 3.3.0 wrote and read the contact. The native program checked both field values, round-tripped XML and a workbook, and exited 0. The JSON output was `{"email":"alice@example.com","name":"Alice"}`. The example metadata and serialization code are published in [Examples #90](https://github.com/GuicedEE/Examples/pull/90).

The frozen Services revision failed in the persistence scanner while opening a numbered GraalVM resource root. The tested ORM 7.4.15.Final repair preserves the resource authority and adds the archive separator. The ORM 8.0.0.CR2 and Reactive 5.1.0.CR3 run also needed Hibernate's supported reflection accessor strategy and registrations for the accessor's module read method and the generated schema logger. The JVM tracer observed both lookups, and the verbose native build applied the Hibernate wrapper's metadata. The Examples builder selects the strategy when the ORM JAR supplies the accessor setting. [Frozen scanner repair](https://github.com/GuicedEE/Services/commit/fd8da259b4c220c81d8604a7859a5766a79e495a) · [ORM 8 wrapper](https://github.com/GuicedEE/Services/pull/166) · [Examples builder](https://github.com/GuicedEE/Examples/pull/91)

Each repaired native executable connected to its own PostgreSQL 17 container using credentials and a port generated after compilation. Hibernate mapped the User entity, created the table and committed the insert. After the executable shut down, a separate SQL connection read exactly `John Doe|john@example.com`. Both fixtures reported successful cleanup. To repeat the probe with a built Persistence/Basic executable, run the following in DevelopmentSuite.

```sh
python3 -B tools/native-fixtures/fixture.py --evidence "$results" postgres -- \
  python3 -B tools/native-reference/verify-persistence.py "$executable" "$results"
```

For the REST exact-metadata control, the original build accepted a connection and passed the HTTP buffer to the tail of the Netty pipeline without producing a response. A traced JVM request and separate native builds with subsets of its metadata identified the HTTP handler entries. Adding five conditional type registrations in the Vert.x integration JAR restored HTTP 200 and 404 with `--exact-reachability-metadata=com.guicedee.examples` and `-XX:MissingRegistrationReportingMode=Exit`. The Guiced Vert.x suite passed all 83 tests. [Vert.x provider change](https://github.com/GuicedEE/Guiced-Vert.x/pull/6)

The ORM 8 image's `-H:+PrintClassInitialization` report places GuiceContext, Guiced Environment, the example database module, Netty's GlobalEventExecutor and Hibernate's AccessorConfiguration at runtime. GraalVM reports simulated initialization for the Jackson ObjectMapper class. The class report and the transaction are linked by executable digest. [Provider files, trace entries, fixture results and class initialization](provider-workloads.json)

The builder also declares workload-specific dynamic proxies when CXF and JAXB are present. The native SOAP example served its generated WSDL, processed a valid request and returned a SOAP fault for an invalid request. The serial example's jSerialComm JNI registration and native library resources were exercised with a two-way pseudoterminal exchange and a missing-device control. That serial run used a separate discovery fix. The Formats check above covers JSON serialization. [SOAP example verification](https://github.com/GuicedEE/Examples/issues/75) · [Cerial component status](https://github.com/GuicedEE/Cerial/issues/1)


Build the serialization and persistence executables from the recorded Examples revision with the corresponding framework and provider JARs installed in an isolated Maven repository. Run the persistence command from each version-specific checkout and give each fixture a fresh evidence directory.

```sh
export MAVEN_ARGS="-Dmaven.repo.local=$repository"
python3 -B tools/native-image/build.py Representations/Formats --inputs-file "$results/formats-inputs.json" \
  --native-option=-Ob --native-option=--parallelism=4 --native-option=-J-Xmx6g --native-option=--verbose \
  --native-option=--exact-reachability-metadata=com.guicedee.examples
./Representations/Formats/target/native-image/representations-example
python3 -B tools/native-image/build.py Persistence/Basic --inputs-file "$results/persistence-inputs.json" \
  --native-option=-Ob --native-option=--parallelism=4 --native-option=-J-Xmx7g --native-option=--verbose
```
