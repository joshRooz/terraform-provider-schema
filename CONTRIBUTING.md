# Contributing

Run `make check` before opening a pull request, and install the commit hook once:

```sh
./scripts/lint-commits.sh --install
```

## Commit grammar

[Conventional Commits](https://www.conventionalcommits.org/), with closed sets for
both halves of the subject.

| | |
| --- | --- |
| Types | `feat` `fix` `docs` `refactor` `test` `chore` `build` `ci` `style` `perf` |
| Scopes | `tooling` `workflows` `docs` `deps` `manifest` `image`, or none |

Keep subjects within 72 characters, lowercase, and without a trailing period. A
`!` subject requires a `BREAKING CHANGE:` footer saying what breaks. The scope set is
closed on purpose: a vocabulary can be read as a changelog, whereas free text becomes
a second description of the subject.

The body is where the reasoning goes. Prefer explaining *why* over restating the
diff, and name a measurement where one decided the matter.

Releases are tagged `v1.2.3`. That is the only tag namespace.

## Module layout

Each module has one reason to change, and every outside dependency goes through a
named seam. That is what keeps the comparison testable with no network and the
splitter testable with no Terraform.

| Module | Responsibility |
| --- | --- |
| `errors` | the one exception type the command line catches |
| `semver` | version precedence and parsing |
| `jsonread` | strict, location-reporting readers for foreign JSON |
| `host` | this machine, in Terraform's own spelling of a platform |
| `scope` | the model: lenses, providers, and the cells they cross to form |
| `manifest` | reads and validates `providers.json` into that model |
| `credentials` | where a token for a private registry comes from |
| `eligibility` | whether a published version can be read here, before any download |
| `registryread` | the readers that turn a registry reply into that judgment's input |
| `registry` | the only network call: discovery, the retry policy, and one GET |
| `process` | where an outside program is run, and the one wording for its failure |
| `tenv` | Terraform versions, installed on demand, selected per subprocess |
| `terraform` | the only code that runs Terraform |
| `materialize` | one side of a comparison: generate, then validate |
| `split` / `merge` | document to file tree and back |
| `shapes` | what Terraform's document contains, and what becomes of each field |
| `rows` | one observed change, and the closed change vocabulary |
| `labels` | how a type is written in a row: the shape, not the expression |
| `changes` | the comparison itself, a pure function of two documents |
| `identities` | comparing what an `import` block names a resource by |
| `signatures` | comparing the call shape a provider function offers |
| `diff` | a comparison along either axis, at three levels of detail |
| `color` | whether output is colored at all, and the one palette if it is |
| `table` | those rows as aligned columns, for a reader rather than `awk` |
| `payload` | those rows as one versioned JSON document, for a program |
| `release` | which version of this tool is running, for the banner and the document |
| `commits` | this grammar, enforced |
| `cli` + `commands/` | the single command; each subcommand owns its arguments |

Six modules under `commands/` serve the subcommand groups rather than being one:

| Module | Responsibility |
| --- | --- |
| `commands/arguments` | the subparser factory, and the flags more than one subcommand shares |
| `commands/helptext` | the one help formatter every parser is built with |
| `commands/resolve` | a parsed command line, turned into the model it named |
| `commands/wiring` | the composition root: where a seam meets its real implementation |
| `commands/report` | a comparison written out for a person, and what a split wrote |
| `commands/formats` | the five `--format` renderers as one table a lookup reads |

Nothing below `cli` and its `commands/` prints or exits, and an error goes to standard
error, so a redirected `--format json` document holds a document or nothing. Under
`src/`, a file stays under 400 lines and a function under 60; when a module outgrows
that, the usual answer is that it was holding two concepts. The test suite holds to
both limits too, and the same answer applies: `test_export_command.py` outgrew the
file limit because it was testing two subcommands, and `versions` is now tested in
`test_versions_command.py` beside it.

## Spelling

American English throughout — `color`, `materialize`, `honored`, `serializes`,
`normalized` — in prose, comments, docstrings and identifiers alike. That is also how
the names this project has to quote are already spelled: the `--color` flag, the
`NO_COLOR` and `FORCE_COLOR` variables, Terraform's own `-no-color`, and HTTP's
`Authorization` header. British spelling survives only where this project is quoting
someone else: a document under `tests/fixtures/` is a byte-for-byte copy of a real
reply, and recorded output names third-party objects as they are actually spelled —
the azurerm provider's own `normalise_resource_id` among them. Editing either would be
editing the evidence.

## Three rules that are not style

**Validate before trusting.** A generated schema is checked for being non-empty,
parseable, and about the provider that was asked for, before it is compared. This is
not hypothetical: `terraform providers schema -json` exits *zero* in an uninitialized
directory and emits `{"format_version": "1.0"}` with no schemas at all. The ladder
lives in `src/tfschema/materialize.py`, whose docstring is the one account of what
the shortcut it replaced used to cost.

**A lens is its exact patch.** A comparison is refused unless `terraform version
-json` reports the version the lens asked for. Reading through the wrong Terraform
answers a different question than the one posed, and silently.

**Object names are never trusted.** They come from third-party provider code and
become file names on export, so they are checked against an allowlist and for
case-insensitive collisions *before* anything is written.

## Adding a provider or a lens

A provider is one line in `providers.json`:

```json
{ "source": "hashicorp/google" }
```

A lens is one line under `terraform.lenses`, and only worth adding if you want it in
the default matrix — `--lens 1.12.2` already works without declaring anything. Two
lenses in the same minor series are refused, because they would share a label.

Run `make validate` after either.

## Tests

```sh
make check
```

Tests drive real code paths against real data: two genuine `random` schema documents
that differ by exactly one added object, and real registry responses including AWS
2.70.3, whose `protocols` field is the single malformed string `["4.0,5.0"]` where
every other record uses two entries. A parser that splits only on the dot reads that
as protocol 4 and silently drops a readable version, so it is pinned by fixture.

Terraform is reached through a protocol, so a test exercises the whole generate →
validate → compare pipeline against a fixture rather than a 168 MB download. Prefer
that seam over mocking a subprocess.

Examples are checked rather than trusted. Every `tfschema` command in `README.md`, in
`EXAMPLES.md` and in every `--help` epilog is parsed back out and validated against
the parser that would run it, so a renamed flag fails the gate instead of misleading a
reader. What a command *prints* cannot be checked without the network, which is the
reason the examples are written to be re-run verbatim: if you change output, re-run
them.
