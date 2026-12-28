# ADR 0052: CI and releases build on drvthru

Status: proposed (2026-12-28). Not yet run: the first CI run and a dry run of
the release workflow are open. Amends ADR 0040 (where CI and the release
workflow build, and how they sign in there) and ADR 0015 (release builds).

## Context

- Since ADR 0040 the flake builds every part of a release but the root, and
  CI and the release workflow had it built on nixbuild.net, with a token in
  the repository secret `NIXBUILD_TOKEN`.
- [drvthru](https://drvthru.iodev.org) builds Nix derivations on demand and
  keeps the results in a binary cache for each tenant. Pinna's owner makes and
  runs it. It lets a GitHub job in by the identity that GitHub gives the job
  (OpenID Connect), so the repository needs no secret for it.
- Every target of the flake is a build for x86_64 Linux. The armv7l and
  aarch64 parts are cross-compiled there, so no ARM builder is needed.
- The first full build in CI (2026-12-01) took 340 builds and about 4
  CPU-hours. The two cross GCCs, armv7l and aarch64, took 1.6 of them, because
  cache.nixos.org has neither, and the six kernels 1.3. The tests used 14 GB
  of memory.

## Decision

- CI and the release workflow build on drvthru, in the tenant `pinna`. What is
  built, and when, stays as in ADR 0040.
- CI is one job. It evaluates all checks and packages together, then builds
  each on its own (`scripts/ci-build.sh`), so one that fails doesn't keep the
  others from being built. Each gets a commit status.
- The build jobs of `ci.yml` and `release.yml` have `id-token: write`. The
  tenant lets in this repository's `main`, its `v*` tags and pull requests
  from its own branches. GitHub gives a pull request from a fork no identity,
  so it builds nothing there, as before.
- The tenant tells repositories and refs apart, not workflows. A job of any
  workflow on `main` that has `id-token: write` could sign in. Besides the
  build jobs only the website's deploy job (`deploy-site.yml`) has it, which
  GitHub Pages needs; it runs one action and no code from npm.
- A dry run of the release workflow is started on `main`. From another branch
  it needs that branch in the tenant's trust.
- The release workflow has the parts built on drvthru and copies them to its
  runner. The root is still built and sealed on the runner.
- The release job writes the private key to the runner's disk only after the
  last build on drvthru. A dry run makes its throwaway key before that,
  because the parts compile in its public half, and then checks that the
  private half isn't in the runner's Nix store. Builds get their inputs from
  that store.
- The workflows take the programs that connect and build from
  `https://drvthru.iodev.org/ci/stable.tar.gz`, always the newest version.
  Pinning a version by its hash is possible, but leaves the trust where it is:
  drvthru builds the parts either way.

## Consequences

- **A release trusts drvthru.** Whoever controls it, its builders or the
  tenant could change what the project key signs. They could also read the
  key: the `pinna-image` that seals the root with it is itself one of the
  parts built there. The same held for nixbuild.net and its account, although
  ADR 0040 says only that the key never leaves GitHub.
- The owner runs drvthru, so one person now holds the repository, the key's
  environment and the builders.
- Without drvthru there is no CI and no release: the job fails when it
  connects, and nothing is built elsewhere instead. A failed release leaves no
  draft. Run the workflow again once drvthru is back, or build the parts with
  `nix build .#release-parts` on a computer.
- `NIXBUILD_TOKEN` is no longer used and can be deleted.
- The first run on drvthru builds everything again, since nothing is copied
  from nixbuild.net.
