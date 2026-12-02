# Native-image release scope

The source candidate is [DevelopmentSuite `bc2013f7`](https://github.com/GuicedEE/DevelopmentSuite/commit/bc2013f7dab9e2494e4901a49669deee526694fe). [candidate.json](candidate.json) records the starting toolchain and platform. [gitlinks.tsv](gitlinks.tsv) pins every recursive gitlink. The [coverage ledger](coverage.tsv) records the GAV and packaging declared by each Maven descriptor, owning repository, workload, fixture, expected artifact, applicable execution modes and verification issue. Some registered modules have independent consumers outside the root Maven profiles. The JWebMP Examples seed is pinned separately until the [submodule registration](https://github.com/GuicedEE/DevelopmentSuite/pull/28) and [reactor](https://github.com/JWebMP/Examples/issues/2) land.

Use the pinned sources for snapshot coordinates. Record the precise build, distribution checksum, compiler/linker, repository inputs and smoke hashes under [DevelopmentSuite #20](https://github.com/GuicedEE/DevelopmentSuite/issues/20). Start with GraalVM JDK 25, Maven Wrapper 4.0.0-rc-7 and Linux x86-64. Record each additional OS and architecture with its own build and launch evidence. [DevelopmentSuite #25](https://github.com/GuicedEE/DevelopmentSuite/issues/25) covers image packaging, including fully application-linked runtimes and JDK images with external modular JARs. MicroProfile certification is tracked in the [MicroProfile TCK project](https://github.com/orgs/GuicedEE/projects/7).

Each execution-mode column expresses the expected path for collecting evidence.

| Value | Meaning |
| --- | --- |
| `direct` | Build and run the artifact or its catalog launchers in this mode. |
| `consumer` | Exercise the library, provider or resource through an application in this mode. |
| `build` | Check resolution, generation or packaging in the relevant consumer build. |
| `pending` | A required artifact, example or supported path needs evidence or implementation. |
| `unsupported` | The candidate explicitly rejects this combination. Capture the negative control where applicable. |
| `n/a` | This mode does not apply to the artifact's role. |

The [discovery and injection reference builds](reference-builds.md) record verified native and JVM behavior for the frozen candidate.

## Required inputs and restrictions

| Input or restriction | Coverage |
| --- | --- |
| Disposable services and authorized substitutes | [Fixture issue](https://github.com/GuicedEE/DevelopmentSuite/issues/23) covers database, broker, SMTP, LDAP/OIDC and Consul services plus serial endpoints. Individual rows name IBM MQ access, hardware or provider-specific inputs. |
| Entitled JWebMP browser assets | [JWebMP licensed fixtures](https://github.com/JWebMP/Examples/issues/61) tracks the required packages, runtime keys and runner access. |
| MCP source and runtime fixture | [MCP component](https://github.com/GuicedEE/mcp/issues/1) tracks the source input. The pinned repository contains a README and no Maven project. [MCP example](https://github.com/GuicedEE/Examples/issues/84) depends on that input. |
| Task Master implementation | [Task Master component](https://github.com/Activity-Master/Task-Master/issues/1) covers the design-only candidate. |
| Guiced runtime scanning in a native executable | Runtime classpath scanning is unsupported in Guiced Native Image. The discovery and injection work includes an explicit unsupported-mode control. [Reference builds](https://github.com/GuicedEE/DevelopmentSuite/issues/21) |
| Entity Assist and Activity Master linked packaging | The candidate supplies separate native executable projects. Record jlink applicability for those launchers in the [packaging issue](https://github.com/GuicedEE/DevelopmentSuite/issues/25). |
| Payments, marketplace and production-oriented providers | Use sanctioned sandbox access or deterministic emulators. Record missing inputs and coverage in the owning component issues. [Benchmarks and production fixtures](https://github.com/GuicedEE/DevelopmentSuite/issues/26) |

## Reproduce the source audit

From a checkout containing this ledger, supply a disposable checkout of the candidate with recursive submodules and the separate Examples seed:

```sh
git clone https://github.com/GuicedEE/DevelopmentSuite.git devsuite-candidate
git -C devsuite-candidate checkout --detach bc2013f7dab9e2494e4901a49669deee526694fe
git -C devsuite-candidate submodule update --init --recursive
git clone https://github.com/JWebMP/Examples.git devsuite-candidate/JWebMP/examples
git -C devsuite-candidate/JWebMP/examples checkout --detach 681620bff81d739730cc5e2fa3887c96040d55b7
python3 -B docs/native-image/verify-candidate.py --checkout devsuite-candidate
```

The verifier reads Git objects by commit, so working-tree or staged files cannot change the candidate inventory. It checks the recursive gitlinks, root profiles, wrapper version, separate catalog and all declared Maven coordinates against the pinned source. Runtime evidence is recorded by the verification issue in each ledger row.
