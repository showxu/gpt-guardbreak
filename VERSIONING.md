# Versioning

The repository has two independent tag series. A commit can carry both tags.

| Git tag | What it identifies | When to create it |
| --- | --- | --- |
| `astra-<major>.<minor>` | The verified reference commit for one Astra generation, for example `astra-6.2` or `astra-6.3` | Once per generation, after the catalog patch and its benchmark results have been verified on the default branch |
| `v0.<minor>.<patch>` | A release of the Guardbreak project, for example `v0.1.0` | When shipping a project release |

## Astra compatibility

Point the model tag at the exact commit containing the tested patch, its reproduction instructions and the recorded results. Check the model ID, reasoning effort and Codex version in [Benchmarks](benchmarks/README.md). A commit may support multiple models. Later changes for the same model use project releases. Keep the original model tag fixed.

## Project releases

During 0.x development, increment the minor number for new capabilities or incompatible changes and reset the patch number to zero. Increment the patch number for compatible fixes. Adding model support alone creates no obligation to publish a project release. The optional plugin owns its version in its [manifest](plugins/gpt-guardbreak/.codex-plugin/plugin.json).

## Publishing tags

Verify the full commit ID on the default branch, the relevant checks and the absence of the tag locally and remotely. Obtain approval for the tag and commit before publishing. Never move a published tag.
