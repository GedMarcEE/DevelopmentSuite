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

## Workload evidence and remaining checks

The [pinned Inject and REST reference builds](reference-builds.md) are the existing runtime receipts for the frozen candidate. Inject establishes the recorded injector, interception, service and shutdown behavior. REST establishes the recorded resource discovery, injector creation, HTTP response and shutdown behavior. Those receipts apply to those workloads and do not establish general Jackson or Hibernate support.

The hosted artifact also contains the [metadata missing/restored control evidence](https://github.com/GuicedEE/DevelopmentSuite/actions/runs/46661451561). The control deliberately omits the exact `Pair#getKey()` reflection registration and expects exit 172 with `MissingReflectionRegistrationError`; the restored control expects the lookup marker and exit 0. The tracked [`check-metadata.sh`](../../tools/native-verification/control/check-metadata.sh), [`metadata.json`](../../tools/native-verification/control/metadata.json) and [verification workflow](../../.github/workflows/native-verification.yml) show how these cases are constructed and run. This demonstrates that the tested exact reflection registration changes that one control's outcome; it does not measure general metadata ownership or provider-library workload compatibility.

The #24 path still needs workload receipts for:

- **Jackson serialization:** build and run a representative candidate Native Image workload that serializes and reads application data with the pinned Jackson modules, and assert the expected JSON result.
- **Hibernate persistence:** build and run a representative native persistence workload against a disposable supported database, exercising the selected Hibernate Core/Reactive/Validator path, entity mapping, persistence operations and shutdown. Record any provider or driver metadata and initialization requirements exposed by the workload.

Until those workloads exist, the packaged Hibernate entries are ownership evidence only, and the Jackson inventory is a bounded absence observation. Neither should be reported as a successful persistence or serialization check.
