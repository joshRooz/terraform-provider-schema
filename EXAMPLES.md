# Examples

The short names (`aws`, `azurerm`, `random`, `tls`) are the ones `providers.json`
declares. `--lens` names a Terraform version, declared or not, and installs it on
first use.

The examples use the shorthands. When there is no manifest to resolve them: name
the provider in full and every Terraform version exactly.

```sh
tfschema diff hashicorp/azurerm 3.117.1 4.0.0 --lens 1.17.2 --format table
tfschema diff hashicorp/random 3.9.1 --across-lenses 1.7.5 1.17.2
```

## What did this release change?

```sh
tfschema diff random 3.8.0 3.9.1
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

With no `--lens`, every lens the manifest declares is reported. The empty second
block is an answer, not a gap: everything that release changed arrived in Terraform
after 1.7, so a stack pinned to 1.7 cannot see any of it.

```sh
tfschema diff random 3.8.0 3.9.1 --lens 1.17 --lens 1.12.2 --lens 1.7
```
```
random/1.17 3.8.0 -> random/1.17 3.9.1
  ephemeral_resource: 1 added
    + random_bytes
  resource: 2 changed
    ~ random_password
    ~ random_string
  3 change(s) in 3 object(s)
random/1.12 3.8.0 -> random/1.12 3.9.1
  ephemeral_resource: 1 added
    + random_bytes
  1 change(s) in 1 object(s)
random/1.7 3.8.0 -> random/1.7 3.9.1
  no schema changes
```

That release added an ephemeral resource, and deprecated the `number` argument of two
others. Terraform 1.17 reports all three facts; 1.12 cannot see a
`deprecation_message`, which arrived in 1.15, so it reports one; 1.7 predates
ephemeral resources too, so it reports nothing at all.

## How do I expand one change?

A major release is too much to read whole — `azurerm` 3.117.1 to 4.0.0 is 534 changes
in 221 objects, and 227 lines of summary. So narrow it in two steps: find the object
in the summary, then name it.

**Which objects moved** (`--format summary`, the default):

```sh
tfschema diff azurerm 3.117.1 4.0.0 --lens 1.17
```
```
azurerm/1.17 3.117.1 -> azurerm/1.17 4.0.0
  data_source: 18 changed, 8 removed
    - azurerm_app_service_environment
    ~ azurerm_cosmosdb_account
    ...
  functions: 2 added
    + normalise_resource_id
    + parse_resource_id
  provider: 1 changed
    ~ provider
  resource: 123 changed, 69 removed
    ...
  534 change(s) in 221 object(s)
```

**What changed about one of them** (`--format table`, this level rendered for a
person; the next section is the same rows rendered for `awk`):

```sh
tfschema diff azurerm 3.117.1 4.0.0 --lens 1.17 --object azurerm_cosmosdb_account \
  --format table
```
```
azurerm/1.17 3.117.1 -> azurerm/1.17 4.0.0
kind         name                      path                              change             detail
data_source  azurerm_cosmosdb_account  connection_strings                attribute_removed  list(string) →
data_source  azurerm_cosmosdb_account  enable_automatic_failover         attribute_removed  bool →
data_source  azurerm_cosmosdb_account  enable_free_tier                  attribute_removed  bool →
data_source  azurerm_cosmosdb_account  enable_multiple_write_locations   attribute_removed  bool →
resource     azurerm_cosmosdb_account  automatic_failover_enabled        computed_cleared
resource     azurerm_cosmosdb_account  connection_strings                attribute_removed  list(string) →
resource     azurerm_cosmosdb_account  enable_automatic_failover         attribute_removed  bool →
resource     azurerm_cosmosdb_account  enable_free_tier                  attribute_removed  bool →
resource     azurerm_cosmosdb_account  enable_multiple_write_locations   attribute_removed  bool →
resource     azurerm_cosmosdb_account  free_tier_enabled                 computed_cleared
resource     azurerm_cosmosdb_account  ip_range_filter                   type_changed       string → set(string)
resource     azurerm_cosmosdb_account  minimal_tls_version               computed_cleared
resource     azurerm_cosmosdb_account  multiple_write_locations_enabled  computed_cleared
  13 change(s) in 2 object(s)
```

**The exact text** (`--format patch`), rendered from the same deterministic bytes
`export` writes:

```sh
tfschema diff random 3.8.0 3.9.1 --lens 1.17 --object random_password --format patch
```
```
# random/1.17 3.8.0 -> random/1.17 3.9.1
--- random/1.17 3.8.0/ephemeral_resource_schemas/random_password.json
+++ random/1.17 3.9.1/ephemeral_resource_schemas/random_password.json
@@ -3,13 +3,13 @@
     "attributes": {
       "bcrypt_hash": {
         "computed": true,
-        "description": "A bcrypt hash of the generated random string. ...",
+        "description": "A bcrypt hash of the generated random password. ...",
```

Prose appears **only** here. Descriptions are excluded from the row vocabulary
deliberately: they dominate the count and change nothing about a module or a policy.
That is why the run above reports a single row for `random_password` while its patch
runs to six hunks — nearly all of it reworded prose.

## Can I ask a question without installing anything?

That is what `--format tsv` exists for: the same rows as the table, tab separated and
with the columns that identify the comparison on every line, so the consumer is
`awk` rather than a reader. The columns are fixed in order — `$5` kind, `$6` name,
`$7` path, `$8` target, `$9` change, `$10` before, `$11` after — and a new column is
only ever appended, so a query written today keeps working.

Every argument this release made mandatory — 28 of them, the fourth being the one
that made every root module name a subscription explicitly:

```sh
tfschema diff azurerm 3.117.1 4.0.0 --lens 1.17 --format tsv \
  | awk -F'\t' '$9=="required_set" {print $5"\t"$6"\t"$7}'
```
```
data_source  azurerm_key_vault_managed_hardware_security_module_role_definition  managed_hsm_id
data_source  azurerm_storage_table_entities                    storage_table_id
data_source  azurerm_storage_table_entity                      storage_table_id
provider     provider                                          subscription_id
resource     azurerm_automation_software_update_configuration  linux.classifications_included
resource     azurerm_automation_software_update_configuration  windows.classifications_included
resource     azurerm_cdn_endpoint_custom_domain                user_managed_https.key_vault_secret_id
resource     azurerm_cosmosdb_sql_container                    partition_key_paths
...
```

Every type that changed — the quietest break, because configuration that still
validates can start producing a different plan:

```sh
tfschema diff azurerm 3.117.1 4.0.0 --lens 1.17 --format tsv \
  | awk -F'\t' '$9=="type_changed" {print $6, $7, $10" -> "$11}'
```
```
azurerm_linux_web_app site_config.auto_heal_setting.trigger.status_code list(object) -> set(object)
azurerm_windows_web_app site_config.auto_heal_setting.trigger.status_code list(object) -> set(object)
azurerm_cosmosdb_account ip_range_filter string -> set(string)
azurerm_subnet delegation.service_delegation.actions list(string) -> set(string)
azurerm_virtual_network address_space list(string) -> set(string)
```

The whole release as a shape, before reading any of it:

```sh
tfschema diff azurerm 3.117.1 4.0.0 --lens 1.17 --format tsv \
  | awk -F'\t' '!/^#/ {count[$9]++} END {for (change in count) printf "%5d  %s\n", count[change], change}' \
  | sort -rn
```
```
  168  attribute_removed
  124  computed_cleared
   77  object_removed
   40  attribute_added
   29  optional_cleared
   28  required_set
   22  block_removed
...
```

The full vocabulary is closed and documented in `src/tfschema/rows.py`: object and
attribute and block added or removed, `type_changed`, `nesting_changed`, the item
count bounds, `schema_version_changed`, `signature_changed`,
`deprecation_message_changed`, and `<flag>_set` / `<flag>_cleared` for each of
`required`, `optional`, `computed`, `sensitive`, `write_only`, `deprecated`,
`required_for_import` and `optional_for_import`.

Three of those are about a whole object rather than something inside it, and the
`target` column (`$8`) says so: `deprecated_set` on an object means the resource
itself is on the way out, `schema_version_changed` means Terraform will upgrade
existing state and then refuse the older provider, and `signature_changed` means a
provider function no longer takes what it took.

## What is this release telling me to stop using?

The upgrade question, and the one a catalog asks first:

```sh
tfschema diff azurerm 4.76.0 5.14.0 --lens 1.17 --format tsv \
  | awk -F'\t' '$9=="deprecated_set" && $8=="object" {print $5"\t"$6}'
```
```
data_source  azurerm_spring_cloud_app
data_source  azurerm_spring_cloud_service
resource     azurerm_spring_cloud_accelerator
resource     azurerm_spring_cloud_active_deployment
resource     azurerm_spring_cloud_api_portal
...
```

That is 31 objects in one release. Dropping the `$8` test widens it to every
deprecation the release declares, including the ones on a single argument.

And the changes you cannot roll back past, because Terraform upgrades stored state to
the new version on first read:

```sh
tfschema diff azurerm 4.76.0 5.14.0 --lens 1.17 --format tsv \
  | awk -F'\t' '$9=="schema_version_changed" {print $6"\t"$10" -> "$11}'
```
```
azurerm_bot_channel_alexa                0 -> 1
azurerm_bot_channel_direct_line_speech   0 -> 1
azurerm_bot_channel_directline           0 -> 1
azurerm_bot_channel_email                0 -> 1
...
```

## How do I feed this to a program?

`--format json` is the contract: one versioned document, the context once per
comparison rather than on every row, and `before`/`after` as separate fields that are
`null`, not `""`, when a change does not carry a value.

```sh
tfschema diff azurerm 3.113.0 3.117.1 --lens 1.17 --object azurerm_storage_account --format json
```
```json
{
  "schema_version": 1,
  "tool_version": "dev",
  "comparisons": [
    {
      "provider": "registry.terraform.io/hashicorp/azurerm",
      "from": {
        "provider_version": "3.113.0",
        "terraform_version": "1.17.2"
      },
      "to": {
        "provider_version": "3.117.1",
        "terraform_version": "1.17.2"
      },
      "counts": {
        "changes": 6,
        "objects": 2
      },
      "changes": [
        {
          "kind": "data_source",
          "name": "azurerm_storage_account",
          "path": "azure_files_authentication.default_share_level_permission",
          "target": "attribute",
          "change": "attribute_added",
          "before": null,
          "after": "string"
        },
        ...
      ]
    }
  ]
}
```

The same questions, in `jq`:

```sh
# every argument this release made mandatory
tfschema diff azurerm 3.117.1 4.0.0 --lens 1.17 --format json \
  | jq -r '.comparisons[].changes[] | select(.change == "required_set") | [.kind, .name, .path] | @tsv'

# everything removed outright, as addresses
tfschema diff azurerm 3.117.1 4.0.0 --lens 1.17 --format json \
  | jq -r '.comparisons[].changes[] | select(.change == "object_removed") | "\(.kind) \(.name)"'
```

```sh
tfschema diff azurerm 3.113.0 3.117.1 --lens 1.17 --object azurerm_storage_account \
  --format json | yq -P
```
```yaml
schema_version: 1
tool_version: dev
comparisons:
  - provider: registry.terraform.io/hashicorp/azurerm
    from:
      provider_version: 3.113.0
      terraform_version: 1.17.2
    to:
      provider_version: 3.117.1
      terraform_version: 1.17.2
    counts:
      changes: 6
      objects: 2
    changes:
      ...
```

## Which of our modules does this break?

Keep a list of the resources you actually use, one per line, and join it against the
rows. No new tool, and it is the same query for every provider:

```sh
tfschema diff azurerm 3.117.1 4.0.0 --lens 1.17 --format tsv > changes.tsv

awk -F'\t' 'NR==FNR {mine[$1]; next} !/^#/ && ($6 in mine) {print $6"\t"$9"\t"$7}' \
  inventory.txt changes.tsv | sort -u
```
```
azurerm_cosmosdb_account        attribute_removed       enable_automatic_failover
azurerm_cosmosdb_account        computed_cleared        automatic_failover_enabled
azurerm_cosmosdb_account        type_changed            ip_range_filter
azurerm_kubernetes_cluster      attribute_added         automatic_upgrade_channel
azurerm_kubernetes_cluster      attribute_added         default_node_pool.auto_scaling_enabled
...
```

Exit status is about whether the comparison could be made, not about whether anything
changed, so a gate decides for itself what counts as blocking:

```sh
if tfschema diff azurerm 3.117.1 4.0.0 --lens 1.17 --format tsv \
     | awk -F'\t' '$9=="object_removed"' | grep --quiet .; then
  echo "this release removes resources; read it before upgrading" >&2
  exit 1
fi
```

## What would upgrading Terraform expose?

The other axis: hold the provider version still and move Terraform.

```sh
tfschema diff random 3.9.1 --across-lenses 1.7 1.17
```
```
random/1.7 3.9.1 -> random/1.17 3.9.1
  ephemeral_resource: 2 added
    + random_bytes
    + random_password
  resource: 2 changed
    ~ random_password
    ~ random_string
  4 change(s) in 4 object(s)
```

Nothing about the provider changed — only which Terraform version read it.

## Can this version be read here at all?

Eligibility comes from registry metadata, before anything downloads:

```sh
tfschema versions tls --all
```
```
hashicorp/tls at registry.terraform.io: 20 of 30 readable on linux_arm64
  - 0.1.0: no linux_arm64 build (built for darwin_amd64, freebsd_386, ..., windows_amd64)
  - 2.0.0: no linux_arm64 build (built for darwin_amd64, freebsd_386, ..., windows_amd64)
  + 3.0.0
  ...
  + 4.4.2
```

One ascending listing, because two ascending groups are not in version order; `+` is a
version that can be read here and `-` one that cannot.

## Hand the schema to something else

`export` writes one file per schema object, with sorted keys, two-space indentation
and a single trailing newline, so two exports of one version are byte-identical:

```sh
tfschema export random 3.9.1 --out ./schema
```
```
./schema/1.17/registry.terraform.io/hashicorp/random: 13 objects in 3 sections
  sections ephemeral_resource_schemas, provider, resource_schemas
./schema/1.7/registry.terraform.io/hashicorp/random: 11 objects in 2 sections
  sections provider, resource_schemas
```

Each lens gets its own subtree, because the Terraform version is part of the content.
From there, any tool that reads files works — `jq`, `grep`, `diff --recursive`, a
policy engine, a commit in your own repository. `merge` turns a subtree back into the
one document Terraform emitted, and refuses any file the metadata does not account
for, which makes it an integrity check as well:

```sh
tfschema merge ./schema/1.17/registry.terraform.io/hashicorp/random | jq '.format_version'
```

`split` is the same decomposition over a document you already have, so it needs
neither Terraform nor the network:

```sh
terraform providers schema -json > schema.json
tfschema split schema.json --out ./tree --provider-version 3.9.1 --terraform-version 1.17.2
```

`split` writes straight into `--out`, where `export` adds a subtree per lens, because
the document it is given describes exactly one Terraform version: the one you name.

## Run it without installing anything

The image carries tfschema, tenv and jq, and no Terraform: each lens installs itself
on first use, which is what makes an undeclared `--lens` work.

```sh
docker run --rm --volume tfschema-work:/work ghcr.io/joshrooz/tfschema \
  diff aws 6.68.0 6.69.1
```

Keep the volume. It holds the installed Terraform versions and the provider plugin
cache, so the next comparison downloads neither. It must be writable **and
executable**: a provider plugin is a downloaded executable, so `--tmpfs /work` or a
`noexec` mount lets `terraform init` succeed and then fails to launch the plugin.
`prepare` checks exactly that, and installs the declared lenses ahead of time:

```sh
docker run --rm --volume tfschema-work:/work ghcr.io/joshrooz/tfschema prepare
```

`jq` is in there for the `--format json` queries above. The entrypoint is `tfschema`,
so a pipeline inside the container runs through a shell:

```sh
docker run --rm --volume tfschema-work:/work --entrypoint sh \
  ghcr.io/joshrooz/tfschema -c \
  'tfschema diff azurerm 3.117.1 4.0.0 --format json \
     | jq -r ".comparisons[].changes[] | select(.change == \"object_removed\") | .name"'
```

Locally, Python 3.11 or newer and [tenv](https://github.com/tofuutils/tenv) — the
image pins 3.14, and nothing about the tool differs between the two:

```sh
make tenv
make diff PROVIDER=azurerm FROM=3.117.1 TO=4.0.0
make diff PROVIDER=random FROM=3.8.0 TO=3.9.1 LENS=1.12.2
```
