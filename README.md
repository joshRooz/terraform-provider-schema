# tfschema

> [!CAUTION]
> The repository contains a vibe coded prototype. **0 lines** of code have been reviewed.

Diff Terraform provider schemas, across a matrix of Terraform versions.

```sh
docker run --rm ghcr.io/joshrooz/tfschema diff aws 6.72.0 6.73.0
```

## The two axes

Terraform launches the _plugin_, asks for its schema, and then serializes the reply through
its own encoder, which emits only the fields that _Terraform version_ knows about. Schema
output is a function of **both** versions.

As an example, one AWS provider binary crossing various Terraform minor versions:

| Terraform | What appears |
| --- | --- |
| 1.8 | `functions` |
| 1.10 | `ephemeral_resource_schemas` |
| 1.11 | the `write_only` attribute flag |
| 1.12 | `resource_identity_schemas` |
| 1.14 | `list_resource_schemas`, `action_schemas` |
| 1.15 | `deprecation_message` text |

Because that list grows, what the document contains is declared in one place, field by
field, with a reason beside each field this tool does not compare. A schema field a
newer Terraform emits that is in neither list is named on stderr rather than skipped
in silence, so an answer that is no longer complete says so.

So "what changed in 6.73.0" may differ per Terraform version, and this tool
supports building a matrix:

```sh
tfschema diff random 3.8.0 3.9.1 --lens 1.17 --lens 1.7
```
```
random/1.17 3.8.0 -> random/1.17 3.9.1
  ephemeral_resource: 1 added
    + random_bytes
  resource: 2 changed
    ~ random_password
    ~ random_string
  3 change(s) in 3 object(s)
random/1.7 3.8.0 -> random/1.7 3.9.1
  no schema changes
```

Through Terraform 1.7 that release changed *nothing*, because everything it changed
arrived in Terraform after 1.7.

The second axis asks the same question the other way round — hold the provider
version still and move Terraform, to see what upgrading Terraform would expose:

```sh
tfschema diff random 3.9.1 --across-lenses 1.7 1.17 --format table
# contrast with
tfschema diff random 3.9.1 --across-lenses 1.14.9 1.17 --format table
```
```
random/1.7 3.9.1 -> random/1.17 3.9.1
kind                name             path    change                       detail
ephemeral_resource  random_bytes             object_added
ephemeral_resource  random_password          object_added
resource            random_password  number  deprecation_message_changed  → **NOTE**: This is deprecated, use `numeric` instead.
resource            random_string    number  deprecation_message_changed  → **NOTE**: This is deprecated, use `numeric` instead.
  4 change(s) in 4 object(s)


random/1.14 3.9.1 -> random/1.17 3.9.1
kind      name             path    change                       detail
resource  random_password  number  deprecation_message_changed  → **NOTE**: This is deprecated, use `numeric` instead.
resource  random_string    number  deprecation_message_changed  → **NOTE**: This is deprecated, use `numeric` instead.
  2 change(s) in 2 object(s)
```

## Install

The container image needs nothing else:

```sh
docker run --rm -v tfschema-work:/work ghcr.io/joshrooz/tfschema diff aws 6.72.0 6.73.0
```

The volume holds the installed Terraform versions and the provider plugin cache,
so a second comparison does not download them again.

The image also carries `jq`, so a `--format json` question can be answered in the
same container rather than piped back to a host that may not have it. The entrypoint
is `tfschema`, so a pipeline runs through a shell:

```sh
docker run --rm --volume tfschema-work:/work --entrypoint sh \
  ghcr.io/joshrooz/tfschema -c \
  'tfschema diff azurerm 4.81.0 5.14.0 --format json \
     | jq -r ".comparisons[].changes[] | select(.change == \"required_set\"  and .kind == \"resource\") | .name"'
```

<!-- untested
Locally, Python 3.11+ and [tenv](https://github.com/tofuutils/tenv):

```sh
make tenv                      # installs the pinned tenv
make diff PROVIDER=random FROM=3.8.0 TO=3.9.1
```

The image pins Python 3.14, where 3.11 is the floor.
-->

## Commands

Each description is the subcommand's own `help` string, in the order `--help` lists
them:

| Command | What it does |
| --- | --- |
| `diff <provider> <from> <to>` | compare two provider versions, once per lens |
| `diff <provider> <version> --across-lenses A B` | compare one version across two Terraform versions |
| `export <provider> <version> --out DIR` | write one provider version's schema as one file per object |
| `versions <provider>` | list the published versions of a provider that can be read here |
| `validate` | validate the manifest and show what it declares |
| `lenses` | print the declared lenses, one label and version per line |
| `prepare` | install every declared lens ahead of time |
| `split <document> --out DIR` | explode a schema document into one file per schema object |
| `merge <directory>` | reassemble an exported directory into one schema document on standard output |
| `lint-commits --message-file FILE` | check one commit message against the repository's grammar |

Every subcommand's `--help` carries examples. [EXAMPLES.md](EXAMPLES.md) demonstrates common questions
with real output.

### Five formats, three levels of detail

1. `--format summary` (the default) names the objects that changed.
1. `--format table` reports every individual change in aligned, colored columns:

    ```sh
    tfschema diff azurerm 3.117.1 4.0.0 --lens 1.17 --object azurerm_virtual_network --format table
    ```
    ```
    azurerm/1.17 3.117.1 -> azurerm/1.17 4.0.0
    kind      name                     path                                                  change             detail
    resource  azurerm_virtual_network  address_space                                         type_changed       list(string) → set(string)
    resource  azurerm_virtual_network  subnet.address_prefix                                 attribute_removed  string →
    resource  azurerm_virtual_network  subnet.address_prefixes                               attribute_added    → list(string)
    resource  azurerm_virtual_network  subnet.default_outbound_access_enabled                attribute_added    → bool
    resource  azurerm_virtual_network  subnet.delegation                                     attribute_added    → list(object)
    resource  azurerm_virtual_network  subnet.private_endpoint_network_policies              attribute_added    → string
    resource  azurerm_virtual_network  subnet.private_link_service_network_policies_enabled  attribute_added    → bool
    resource  azurerm_virtual_network  subnet.route_table_id                                 attribute_added    → string
    resource  azurerm_virtual_network  subnet.service_endpoint_policy_ids                    attribute_added    → set(string)
    resource  azurerm_virtual_network  subnet.service_endpoints                              attribute_added    → set(string)
      10 change(s) in 1 object(s)
    ```

1. `--format tsv` is the same rows, tab separated and with every identifying column on every line

    ```sh
    # every argument this release made mandatory
    tfschema diff aws 6.68.0 6.69.1 --format tsv | awk -F'\t' '$9=="required_set"'

    # everything that happened to one resource
    tfschema diff aws 6.68.0 6.69.1 --object aws_s3_bucket --format tsv
    ```

1. `--format json` is the same rows as one versioned document.

    ```sh
    tfschema diff random 3.8.0 3.9.1 --lens 1.17 --format json
    ```

    <details><summary>JSON Output</summary>

    ```json
    {
      "schema_version": 2,
      "tool_version": "0.1.0.dev0",
      "comparisons": [
        {
          "provider": "registry.terraform.io/hashicorp/random",
          "from": {
            "provider_version": "3.8.0",
            "terraform_version": "1.17.2"
          },
          "to": {
            "provider_version": "3.9.1",
            "terraform_version": "1.17.2"
          },
          "counts": {
            "changes": 3,
            "objects": 3
          },
          "changes": [
            {
              "kind": "ephemeral_resource",
              "name": "random_bytes",
              "path": "",
              "target": "object",
              "change": "object_added",
              "before": null,
              "after": null
            },
            {
              "kind": "resource",
              "name": "random_password",
              "path": "number",
              "target": "attribute",
              "change": "deprecation_message_changed",
              "before": null,
              "after": "**NOTE**: This is deprecated, use `numeric` instead."
            },
            {
              "kind": "resource",
              "name": "random_string",
              "path": "number",
              "target": "attribute",
              "change": "deprecation_message_changed",
              "before": null,
              "after": "**NOTE**: This is deprecated, use `numeric` instead."
            }
          ]
        }
      ]
    }
    ```
    </details>

1. `--format patch` gives the exact text, rendered from the same deterministic bytes `export` writes.

    ```sh
    tfschema diff random 3.8.0 3.9.1 --lens 1.17 --format patch
    ```

    <details><summary>Patch output</summary>

    ```diff
    # random/1.17 3.8.0 -> random/1.17 3.9.1
    --- random/1.17 3.8.0/ephemeral_resource_schemas/random_bytes.json
    +++ random/1.17 3.9.1/ephemeral_resource_schemas/random_bytes.json
    @@ -0,0 +1,29 @@
    +{
    +  "block": {
    +    "attributes": {
    +      "base64": {
    +        "computed": true,
    +        "description": "The generated bytes presented in base64 string format.",
    +        "description_kind": "plain",
    +        "sensitive": true,
    +        "type": "string"
    +      },
    +      "hex": {
    +        "computed": true,
    +        "description": "The generated bytes presented in lowercase hexadecimal string format. The length of the encoded string is exactly twice the `length` parameter.",
    +        "description_kind": "plain",
    +        "sensitive": true,
    +        "type": "string"
    +      },
    +      "length": {
    +        "description": "The number of bytes requested. The minimum value for length is 1.",
    +        "description_kind": "plain",
    +        "required": true,
    +        "type": "number"
    +      }
    +    },
    +    "description": "-> If the managed resource doesn't have a write-only argument available for the secret (first introduced in Terraform 1.11), then the secret can only be created with the managed resource variant of [`random_bytes`](https://registry.terraform.io/providers/hashicorp/random/latest/docs/resources/bytes).\n\nGenerates ephemeral random bytes using a cryptographic random number generator.\n\nThe primary use-case for generating ephemeral random bytes is to be used in combination with a write-only argument in a managed resource, which will avoid Terraform storing the secret value in the plan or state file.",
    +    "description_kind": "plain"
    +  },
    +  "version": 0
    +}
    --- random/1.17 3.8.0/ephemeral_resource_schemas/random_password.json
    +++ random/1.17 3.9.1/ephemeral_resource_schemas/random_password.json
    @@ -3,13 +3,13 @@
        "attributes": {
          "bcrypt_hash": {
            "computed": true,
    -        "description": "A bcrypt hash of the generated random string. **NOTE**: If the generated random string is greater than 72 bytes in length, `bcrypt_hash` will contain a hash of the first 72 bytes.",
    +        "description": "A bcrypt hash of the generated random password. **NOTE**: If the generated random password is greater than 72 bytes in length, `bcrypt_hash` will contain a hash of the first 72 bytes.",
            "description_kind": "plain",
            "sensitive": true,
            "type": "string"
          },
          "length": {
    -        "description": "The length of the string desired. The minimum value for length is 1 and, length must also be >= (`min_upper` + `min_lower` + `min_numeric` + `min_special`).",
    +        "description": "The length of the password desired. The minimum value for length is 1 and, length must also be >= (`min_upper` + `min_lower` + `min_numeric` + `min_special`).",
            "description_kind": "plain",
            "required": true,
            "type": "number"
    @@ -57,14 +57,14 @@
            "type": "bool"
          },
          "override_special": {
    -        "description": "Supply your own list of special characters to use for string generation.  This overrides the default character list in the special argument.  The `special` argument must still be set to true for any overwritten characters to be used in generation.",
    +        "description": "Supply your own list of special characters to use for password generation.  This overrides the default character list in the special argument.  The `special` argument must still be set to true for any overwritten characters to be used in generation.",
            "description_kind": "plain",
            "optional": true,
            "type": "string"
          },
          "result": {
            "computed": true,
    -        "description": "The generated random string.",
    +        "description": "The generated random password.",
            "description_kind": "plain",
            "sensitive": true,
            "type": "string"
    --- random/1.17 3.8.0/resource_schemas/random_password.json
    +++ random/1.17 3.9.1/resource_schemas/random_password.json
    @@ -3,7 +3,7 @@
        "attributes": {
          "bcrypt_hash": {
            "computed": true,
    -        "description": "A bcrypt hash of the generated random string. **NOTE**: If the generated random string is greater than 72 bytes in length, `bcrypt_hash` will contain a hash of the first 72 bytes.",
    +        "description": "A bcrypt hash of the generated random password. **NOTE**: If the generated random password is greater than 72 bytes in length, `bcrypt_hash` will contain a hash of the first 72 bytes.",
            "description_kind": "plain",
            "sensitive": true,
            "type": "string"
    @@ -24,7 +24,7 @@
            ]
          },
          "length": {
    -        "description": "The length of the string desired. The minimum value for length is 1 and, length must also be >= (`min_upper` + `min_lower` + `min_numeric` + `min_special`).",
    +        "description": "The length of the password desired. The minimum value for length is 1 and, length must also be >= (`min_upper` + `min_lower` + `min_numeric` + `min_special`).",
            "description_kind": "plain",
            "required": true,
            "type": "number"
    @@ -67,6 +67,7 @@
          "number": {
            "computed": true,
            "deprecated": true,
    +        "deprecation_message": "**NOTE**: This is deprecated, use `numeric` instead.",
            "description": "Include numeric characters in the result. Default value is `true`. If `number`, `upper`, `lower`, and `special` are all configured, at least one of them must be set to `true`. **NOTE**: This is deprecated, use `numeric` instead.",
            "description_kind": "plain",
            "optional": true,
    @@ -80,14 +81,14 @@
            "type": "bool"
          },
          "override_special": {
    -        "description": "Supply your own list of special characters to use for string generation.  This overrides the default character list in the special argument.  The `special` argument must still be set to true for any overwritten characters to be used in generation.",
    +        "description": "Supply your own list of special characters to use for password generation.  This overrides the default character list in the special argument.  The `special` argument must still be set to true for any overwritten characters to be used in generation.",
            "description_kind": "plain",
            "optional": true,
            "type": "string"
          },
          "result": {
            "computed": true,
    -        "description": "The generated random string.",
    +        "description": "The generated random password.",
            "description_kind": "plain",
            "sensitive": true,
            "type": "string"
    --- random/1.17 3.8.0/resource_schemas/random_string.json
    +++ random/1.17 3.9.1/resource_schemas/random_string.json
    @@ -60,6 +60,7 @@
          "number": {
            "computed": true,
            "deprecated": true,
    +        "deprecation_message": "**NOTE**: This is deprecated, use `numeric` instead.",
            "description": "Include numeric characters in the result. Default value is `true`. If `number`, `upper`, `lower`, and `special` are all configured, at least one of them must be set to `true`. **NOTE**: This is deprecated, use `numeric` instead.",
            "description_kind": "plain",
            "optional": true,
    ```
    </details>

### Color

| | |
| --- | --- |
| `--color never` / `--color always` | an explicit instruction, which wins over everything |
| `NO_COLOR` | set to anything non-empty, color is off ([no-color.org](https://no-color.org)) |
| `FORCE_COLOR` | keeps color in a pipe, as CI logs want; `FORCE_COLOR=0` means off |

`--color` belongs to the subcommand, so it goes after it — `tfschema diff --color
never --help` — and it governs that command's help text as well as its output.

```sh
tfschema diff azurerm 3.117.1 4.0.0 --format patch | less -R   # keep the color
tfschema diff azurerm 3.117.1 4.0.0 --format patch --color never > changes.patch
```

## Scope

`providers.json` declares the default lens matrix and the providers addressable by
short name — `aws`, `azurerm`, `random`, `tls`. It is a default, not a limit:
`--lens` takes any Terraform version, declared or not, and installs it on demand.

It is also optional. A command line that names its provider in full and its Terraform
version exactly has already said everything the manifest would have said, so there is
nothing left to read:

```sh
cd /anywhere
tfschema diff hashicorp/random 3.8.0 3.9.1 --lens 1.17.2
tfschema versions registry.terraform.io/hashicorp/tls
```

The manifest is what resolves the two shorthands. A short name is one: only
`providers.json` knows that `azurerm` means `hashicorp/azurerm`. A label is the
other: `--lens 1.17` means the patch the manifest pinned, where `--lens 1.17.2` means
itself. Ask for a shorthand with nothing declared and the error says so rather than
guessing. A path named with `--manifest` must exist — absent by default is a state of
the world, absent when you asked for it is a mistake.

`validate`, `lenses` and `prepare` are about the manifest, so for those a missing one
is still an error.

### A private registry

> [!NOTE]
> The private registry code path has not been tested

Name its host in front of the provider, and the rest follows Terraform's own
conventions: the host is asked what it serves at `/.well-known/terraform.json`, and a
token comes from `TF_TOKEN_<host>` or from the file `terraform login` writes.

```sh
export TF_TOKEN_registry_example_com=...        # or: terraform login registry.example.com
tfschema diff registry.example.com/acme/thing 1.4.0 1.5.0 --lens 1.17.2
```

The host's dots become underscores in the variable name, and a dash becomes a double
underscore — `TF_TOKEN_my__registry_example_com` for `my-registry.example.com`. The
environment wins over the file, as it does for Terraform. The `credentials` block in
a hand-written `.terraformrc` is **not** read: it is HCL, and parsing HCL would mean
a dependency this tool does not have.

Discovery matters because a private registry rarely serves `/v1/providers/`: the
protocol says the base URL comes from the discovery document, so that is where it is
read from. The public registry is the one host skipped, since its base is already in
the default. An unauthenticated request that comes back 401 names the variable to set
rather than reporting a bare failure.

In the container, pass the token through and nothing else changes:

```sh
docker run --rm --volume tfschema-work:/work --env TF_TOKEN_registry_example_com \
  ghcr.io/joshrooz/tfschema diff registry.example.com/acme/thing 1.4.0 1.5.0 --lens 1.17.2
```

Adding a provider is one line, and the next command uses it. There is nothing to
rebuild afterward, because nothing is stored.

## Eligibility

Not every published version can be read on every machine. A version with no build
for this platform, or one speaking a plugin protocol Terraform cannot launch, is
reported with the reason before anything is downloaded:

```sh
tfschema versions tls --all
```
```
hashicorp/tls at registry.terraform.io: 20 of 30 readable on linux_arm64
  - 2.0.0: no linux_arm64 build (built for darwin_amd64, linux_amd64, ...)
  + 3.0.0
  ...
```

## Development

```sh
make tools      # the pinned shellcheck and actionlint, once
make check      # ruff, shellcheck, actionlint, mypy --strict, pytest, the manifest
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the commit grammar and the module layout.
