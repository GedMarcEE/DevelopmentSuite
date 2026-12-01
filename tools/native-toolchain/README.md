# Native toolchain smoke

The [Native toolchain smoke workflow](../../.github/workflows/native-toolchain-smoke.yml) uses the candidate in [candidate.txt](candidate.txt) and every Git revision recorded by its submodules. It runs on the Ubuntu 24.04 x86-64 GitHub-hosted runner. The evidence records the actual runner image, GCC, GNU linker and libc versions. The C probe checks the libc and zlib development headers and libraries.

The workflow verifies the SHA-256 of GraalVM Community JDK 25.0.5.1 (GraalVM CE 25.6.5.1+2.1) before unpacking it. The repository wrapper downloads and verifies Maven 4.0.0-rc-7. If the primary download fails, the verifier retries from Maven Central's alternate host with the same pinned checksum. The candidate build uses a new wrapper cache and an empty Maven artifact repository. Maven Central supplies released third-party dependencies. The Guiced, JWebMP, Entity Assist and Activity Master snapshots come from the selected source reactor. Candidate checkout access uses the existing GitHub Actions `BUILD_TOKEN` secret when configured.

The JVM smoke JAR exercises Guiced's `Pair`, JWebMP's attribute-name formatting, Entity Assist's sort-direction enum and Activity Master's telephone DTO. The C probe checks the native compiler and linker offline, and the toolchain log records `native-image --version`. Native executable coverage is tracked separately in [DevelopmentSuite #21](https://github.com/GuicedEE/DevelopmentSuite/issues/21).

To reproduce locally on Linux x86-64, use a disposable clone and a separate path for evidence. The host needs Git, Bash, curl, tar, unzip, coreutils, GCC, binutils, libc development headers and zlib development headers. Cloning and building require GitHub and Maven Central access.

```sh
candidate_dir=$(mktemp -d)
evidence_dir=$(mktemp -d)
git clone https://github.com/GuicedEE/DevelopmentSuite.git "$candidate_dir"
git -C "$candidate_dir" checkout --detach "$(cat tools/native-toolchain/candidate.txt)"
git -C "$candidate_dir" submodule update --init --checkout --recursive --jobs 8
tools/native-toolchain/verify.sh "$candidate_dir" "$evidence_dir"
```

The build writes Maven outputs into the disposable clone. The script removes the temporary GraalVM install, Maven wrapper cache, artifact repository and smoke workspace on exit. After checking the logs, the disposable clone can also be removed.

The workflow uploads the candidate Git revisions, environment, run URL, build and launch commands, resolved runtime dependency tree, JAR and dependency hashes, JVM assertions and cleanup status. A successful launch prints `CANDIDATE_SMOKE_OK Guiced JWebMP EntityAssist ActivityMaster`.
