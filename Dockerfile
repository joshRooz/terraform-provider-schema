# tfschema in a container, so comparing two provider releases needs nothing
# installed but a container runtime.
#
# The image carries tfschema, tenv and jq, and no Terraform. Each lens installs
# itself on first use, which is what makes `--lens <any version>` work; baking the
# declared pair in would add some 190 MB and still not cover an undeclared one. Warm
# a volume in one step with `prepare` instead.
#
# jq is here for the reader, not for the tool: nothing in the package shells out to
# it. It is what makes `--format json` answerable in the same container, rather than
# piped back to a host that may have no jq either. The entrypoint is still tfschema,
# so a query runs through a shell: see README.md.
#
# No git either. Nothing in the runtime path shells out to it: a comparison is
# generated rather than read from history, and a patch is rendered with difflib.

# Kept in step with .tool-versions, which the image workflow passes explicitly so the
# two cannot drift. Pinned to the patch rather than the series, because a floating
# tag makes a rebuild a different image with the same name.
ARG PYTHON_VERSION=3.14.7

# ---- fetched binaries -------------------------------------------------------------
# Fetched by the same scripts a developer runs, verified against the checksums file
# each release publishes, and pinned by .tool-versions. Running them here rather than
# reimplementing the downloads is the point: one definition of how each tool arrives.
# One stage for both, because apt and the certificate bundle are wanted once.
FROM python:${PYTHON_VERSION}-slim AS tools

RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt/lists,sharing=locked \
    apt-get update \
    && apt-get install --assume-yes --no-install-recommends ca-certificates curl

WORKDIR /src
COPY .tool-versions ./
COPY scripts/fetch-tenv.sh scripts/fetch-jq.sh scripts/
RUN ./scripts/fetch-tenv.sh /out \
    && ./scripts/fetch-jq.sh /out

# ---- runtime ----------------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS runtime

LABEL org.opencontainers.image.title="tfschema" \
      org.opencontainers.image.description="Diff Terraform provider schemas across a matrix of Terraform versions" \
      org.opencontainers.image.source="https://github.com/joshRooz/terraform-provider-schema" \
      org.opencontainers.image.licenses="MPL-2.0"

COPY --from=tools /out/tenv /usr/local/bin/tenv
COPY --from=tools /out/jq /usr/local/bin/jq

# The work root holds installed Terraform versions, the provider plugin cache and the
# working directory each comparison generates into, so it is the one path that must
# be writable AND executable: a provider plugin is a downloaded executable, and on a
# noexec mount `terraform init` succeeds and then fails to launch it. Mount a named
# volume here to keep downloads between runs; `--tmpfs /work` will not work, and
# tfschema says so rather than letting Terraform fail obscurely.
ENV TFSCHEMA_WORK_ROOT=/work \
    TENV_ROOT=/work/tenv \
    TENV_AUTO_INSTALL=true \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /build
COPY pyproject.toml README.md ./
COPY src/ src/
# No runtime dependencies, so this resolves nothing over the network. The installed
# metadata is also what makes `--version` report a real version with no git present.
RUN pip install --no-cache-dir --disable-pip-version-check . \
    && rm --recursive --force /build

# The manifest is read from the working directory, so it travels with the image and
# a bare `docker run` has the declared lens matrix available. It lives outside the
# work root deliberately: mounting a volume at /work would otherwise shadow it, and
# a volume is exactly what anybody keeping their downloads between runs will mount.
COPY providers.json /opt/tfschema/providers.json

RUN useradd --create-home --uid 10001 tfschema \
    && mkdir --parents /work \
    && chown --recursive tfschema:tfschema /work
USER tfschema
WORKDIR /opt/tfschema

ENTRYPOINT ["tfschema"]
CMD ["--help"]
