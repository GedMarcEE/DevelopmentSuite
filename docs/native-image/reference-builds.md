# Native discovery and injection references

The frozen source candidate for [DevelopmentSuite #21](https://github.com/GuicedEE/DevelopmentSuite/issues/21) is
`bc2013f7dab9e2494e4901a49669deee526694fe`. It pins Guiced Examples
`6d17b335d8e257e606d279dc1fe49fd702626258` and the Guice AOT owner
`4679827e15575fe363e53c80ca7bc567fe5677a5`. The build uses the [pinned toolchain](../../tools/native-toolchain/README.md)
and an empty Maven repository.

| Reference | Observed behavior |
| --- | --- |
| Frozen Inject | Native Image loaded one metadata provider and prepared one intercepted class. The executable created a Guice injector, ran the post-startup service, printed `[intercepted] Hello, World!`, completed three pre-destroy handlers with zero failures, and exited 0. |
| Frozen Inject with `GUICEDEE_DISCOVERY_MODE=scan` | The same binary reported `runtime classpath scanning is unavailable`, skipped the post-startup hook, completed cleanup, and exited 1. |
| Frozen REST | Native Image loaded one metadata provider. The executable discovered the REST resource, created a runtime injector and answered `GET /hello/World` with HTTP 200 and `Hello, World!`. SIGTERM led to exit 143, four pre-destroy handlers with zero failures, and a closed listening socket. |
| Inject scope control | On a separate Guiced Examples checkout, two injector lookups returned identical references to the singleton Greeter. Interception and clean shutdown still passed. |
| JVM regression | `JvmCompatibilityTest` (2), `AheadOfTimeEnhancerTest` (1), and `LocalScopeTest` (8) passed with no skips. |

The REST verifier uses `HTTP_PORT=0` so Vert.x allocates its own loopback port. It disables the independent
Log4j shutdown hook for that process so Guice can log the completion of its own shutdown hook.

The pinned [metadata ownership record](metadata-ownership.md) documents packaged classpath evidence, Java feature registrations and the remaining provider workload checks.

## Reproduce the run

Use Linux x86-64 and set `JAVA_HOME` to GraalVM Community JDK 25.0.5.1 (GraalVM CE 25.6.5.1+2.1).
Run this from a DevelopmentSuite checkout containing [the verifier](../../tools/native-reference/verify.sh).

```sh
git clone https://github.com/GuicedEE/DevelopmentSuite.git devsuite-candidate
git -C devsuite-candidate checkout --detach bc2013f7dab9e2494e4901a49669deee526694fe
git -C devsuite-candidate submodule update --init --checkout --recursive --jobs 8
tools/native-reference/verify.sh devsuite-candidate reference-evidence
```

To include the singleton control, pass a third argument pointing to a clean Guiced Examples checkout containing the
singleton check at commit `e1fe1ad2bca89d7334ad3e798f099d9be3c5c763`.

```sh
tools/native-reference/verify.sh devsuite-candidate reference-evidence-with-scope guiced-scope-examples
```

The verifier records the candidate and optional control revisions, tool versions, exact Maven commands and build logs.
It caps Native Image compilation at four workers and a 10 GiB compiler heap. The runtime verifier records binaries'
SHA-256 digests, executable paths, child process results, and the REST port and response in `runtime-results.json`.
The launch logs contain the startup, interception, scope, scan rejection, and cleanup assertions. Maven outputs stay
in the disposable checkouts. The script removes the temporary Maven repository, wrapper and Native Image caches.

## Recorded evidence

Run `20261130T171636Z` used Linux x86-64, GCC 16.2.1, GNU ld 2.47.20260726, GraalVM CE 25.6.5.1+2.1,
and Maven 4.0.0-rc-7. It verified all 130 recursive gitlinks and removed its temporary build cache with exit 0.

| Executable | SHA-256 |
| --- | --- |
| Frozen Inject | `fdc5335f3525c170e88297e47a4c430fb8dd0b8a8c1bdea3bf202cfe0fa0def5` |
| Frozen REST | `6e4df15d78a970dcd3475142062816177c94de45b7982e4ac5509247c6f4c80b` |
| Inject scope control | `2999e9f8b9dc7aa4edcddff4abdf1369f684ab2ba3c3bc8ad8017b2866a4fba8` |
