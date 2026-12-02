# jlink packaging for Guiced applications

Use a JDK 25 distribution with jlink and JMODs. Build the archive on its target operating system and architecture. The candidate in [candidate.json](candidate.json) pins the Guiced Examples and benchmark sources through its Git tree. Native executable checks use a separate build and acceptance path.

| Packaging | Contents and launch | Candidate examples |
| --- | --- | --- |
| Fully application-linked | The jlink image contains the application and resolved named modules in `lib/modules`. Use the generated module launcher in `bin`, such as `bin/example` or `bin/benchmark` on Linux. `bin/java --list-modules` includes the application. | 61 Guiced example siblings use Maven `jlink` packaging. The benchmark jlink and cdi-jlink profiles and the website backend use the same mode. |
| External module path | The linked JDK contains platform modules. The application and dependencies are packaged as JARs in `modules/`. Keep that directory with the image and invoke its `bin/example` wrapper on Unix or its `bin/example.bat` wrapper with a Windows-built image. The wrapper passes the module path and entry point to the packaged Java. | Vertx/Grpc, IBMMQ/Basic, Persistence/Cassandra and Persistence/Oracle. |

jlink requires named modules to be explicitly linkable when including them in the image. An automatic dependency that cannot be linked must remain on the external module path or be replaced by a valid explicit module. Move the whole image when packaging or deploying. Linux launchers and runtime binaries require a compatible Linux target. Windows launcher behavior remains a platform-specific verification case.

## Candidate checks

| Component | Packaging and verification |
| --- | --- |
| Guiced Examples | Every JLink sibling has an owner and packaging mode in the [catalog ledger](https://github.com/GuicedEE/Examples/blob/fb719818a8bc30ec87452ed153d2853a055b46d5/tools/native-image/COVERAGE.md). The archive tests below exercised Inject/Basic and Vertx/Grpc. The other external modules require entitled IBM MQ or Oracle access, or a disposable Cassandra service. Their individual delivery issues track runtime evidence. |
| Benchmarks | `guicedee-jlink` and `guicedee-scan-jlink` link the SPI and scanner applications. `guicedee-cdi-jlink` and `guicedee-cdi-spi-jlink` link CDI variants. The generated `benchmark` launcher runs the corresponding application under the benchmark workflow. [Benchmark runtime checks](https://github.com/GuicedEE/DevelopmentSuite/issues/26) |
| Website backend | `GuicedEE/website-backend-jlink` packages the named backend module and generates `site-launcher` for `com.guicedee.websitebackend.Boot`. Use the backend's configured service fixtures. [Backend packaging checks](https://github.com/GuicedEE/DevelopmentSuite/issues/31) |

## Reproduce the representative runs

Use the pinned Maven 4.0.0-rc-7 wrapper and GraalVM JDK 25.0.5.1 from the [toolchain instructions](../../tools/native-toolchain/README.md). Create a disposable checkout at DevelopmentSuite `bc2013f7dab9e2494e4901a49669deee526694fe` with recursive submodules. Its Guiced Examples gitlink is `6d17b335d8e257e606d279dc1fe49fd702626258`. Run the following from the checkout containing this guide. Set `candidate` to the disposable checkout's absolute path and export the pinned `JAVA_HOME`.

```bash
tooling=$PWD
candidate=/absolute/path/to/devsuite-candidate
maven_repo=$(mktemp -d)
export PATH="$JAVA_HOME/bin:$PATH"
maven=("$tooling/mvnw" -B -ntp
  -s "$tooling/tools/native-toolchain/central-settings.xml"
  -is "$tooling/tools/native-toolchain/central-settings.xml"
  "-Dmaven.repo.local=$maven_repo" -Dmaven.test.skip=true -Dmaven.javadoc.skip=true -Dgpg.skip=true)
(
  cd "$candidate"
  "${maven[@]}" -f GuicedEE/services/Maven/flatten-maven-plugin/pom.xml clean install
  "${maven[@]}" -Pguicedee-boms clean install
  "${maven[@]}" '-P?guicedee-boms,?guicedee,?services,?guicedee-native' \
    -pl GuicedEE/native-image,GuicedEE/rest -am clean install
)
examples=$candidate/GuicedEE/examples
(
  cd "$examples"
  "${maven[@]}" -pl Inject/Basic/JLink,Vertx/Grpc/JLink -am clean package
)
tools/jlink-verification/check-images.sh \
  "$examples/Inject/Basic/JLink/target/inject-basic-jlink-2.7.0-SNAPSHOT.zip" \
  "$examples/Vertx/Grpc/JLink/target/vertx-grpc-jlink-2.7.0-SNAPSHOT.zip" \
  jlink-evidence
```

The verifier extracts each archive, records SHA-256 hashes and module inventories, then runs its own launcher from a separate working directory with an empty home. It bounds each run to 30 seconds, checks `Hello, World!`, verifies Guice shutdown and checks that the gRPC listener closed.

Run `20261130T171813Z` passed on Linux x86-64. The fully linked image listed 65 modules, including the injector example. The external image listed 31 linked JDK modules and 90 with its packaged module path. Both launchers exited zero. The evidence retains [archive and image hashes](jlink-evidence/images.txt), [application-linked modules](jlink-evidence/linked-modules.txt), [external JDK modules](jlink-evidence/external-jdk-modules.txt), [external application modules](jlink-evidence/external-app-modules.txt), [injector output](jlink-evidence/linked-launch.log), [gRPC output](jlink-evidence/external-launch.log) and [cleanup status](jlink-evidence/cleanup.txt).
