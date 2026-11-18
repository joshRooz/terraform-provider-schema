"""Diff Terraform provider schemas across a matrix of Terraform versions.

Schema output is a function of both the provider version and the Terraform version,
because Terraform serializes the plugin's reply through its own encoder and emits
only the fields that version knows about. Answering "what changed in this release"
therefore means naming which Terraform is asking, and this tool makes that an axis
rather than a hidden variable.

Nothing is stored. Both sides of a comparison are generated on demand and discarded,
which is cheap for the question actually being asked: one ``terraform init`` serves
every lens, so a matrix of Terraform versions costs no more than a single one.

The package is layered so that each module has one reason to change:

``errors``       the one exception type the command line has to catch
``semver``       version precedence and parsing
``jsonread``     strict, location-reporting readers for JSON that arrives from elsewhere
``host``         this machine, in Terraform's own spelling of a platform
``scope``        the model: lenses, providers, and the cells they cross to form
``manifest``     reads and validates ``providers.json`` into that model
``credentials``  where a token for a private registry comes from, in Terraform's order
``eligibility``  whether a published version can be read here, before any download
``registryread`` the readers that turn a registry reply into that judgment's input
``registry``     the only code that makes a network call: discovery, retries, one GET
``process``      where an outside program is run, and the one wording for its failure
``tenv``         Terraform versions, installed on demand and selected per subprocess
``terraform``    the only code that runs Terraform, and the working directory it runs in
``materialize``  one side of a comparison: generate, then validate
``split``        schema document to file tree, in memory or on disk
``merge``        file tree back to one document, and a tree integrity check
``rows``         one observed change, and the closed vocabulary of what can change
``changes``      the comparison itself, a pure function of two documents
``diff``         a comparison along either axis, at three levels of detail
``color``       whether output is colored at all, and the one palette if it is
``table``        those rows as aligned columns, for a reader rather than ``awk``
``payload``      those rows as one versioned JSON document, for a program
``release``      which version of this tool is running, for the banner and the document
``commits``      the commit grammar, written and enforced in one place
``cli``          the single command, and the only layer that decides an exit status
``commands``     one module per group of subcommands, each owning its own arguments

Within ``commands``, six modules serve the subcommand groups rather than being one:
``arguments`` declares the parser and the flags more than one subcommand shares,
``helptext`` is the one help formatter every parser is built with, ``resolve`` turns a
parsed command line into the model, ``wiring`` is the composition root where a seam
meets its real implementation, ``report`` writes a comparison out for a person, and
``formats`` is the table of renderers ``--format`` chooses between.

Nothing below ``cli`` and the ``commands`` beside it prints or exits, and a message
about something going wrong goes to standard error, so a redirected ``--format json``
document is never a document with an apology in it.

Every outside dependency goes through a named seam: the network through ``registry``,
an outside program through ``process``, Terraform itself through ``terraform``, and
the machine through ``host``. That is what keeps the comparison testable with no
network, the splitter testable with no Terraform, and the whole pipeline testable
with no provider download: the tests run it against two real schema documents held
as fixtures.
"""
