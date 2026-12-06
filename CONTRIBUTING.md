# Maintaining WOOA

The author maintains this course project and does not accept unsolicited pull requests. See [LICENSE](LICENSE) for reuse terms. The guidance below applies to changes the author makes or authorizes.

Read [the project overview](README.md) and [the review rules](AGENTS.md) before changing the pipeline or file actions. Describe the user problem and the requirement affected in each proposed change.

Use synthetic files for reproduction. Include the Windows and Python versions, the command or user action, the expected result and what happened. Keep documents, real scan exports, local databases and credentials out of GitHub.

Run `python -m pytest -q` and include the result. Define any new fixture expectations independently of the implementation. For changes to duplicate verification, the validator or confirmed file actions, record the required author review and relevant checks before committing. Record material AI assistance and author corrections in the commit message.
