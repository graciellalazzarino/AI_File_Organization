"""Windows Optimization and Organization Assistant (WOOA).

An on-demand, read-only analysis pipeline. It produces a report of measured
facts and reviewable suggestions. It never moves, deletes, renames files or
terminates processes - accepting a recommendation only records a decision.
"""

__version__ = "0.1.0"

# Version identifiers recorded on every recommendation (NFR-04, NFR-11).
# Bump the matching value whenever a rule, prompt or extractor changes.
RULES_VERSION = "rules-0.2"  # 0.2: empty files are not grouped as duplicates
EXTRACTOR_VERSION = "extract-0.1"
PROMPT_VERSION = "category-prompt-0.2"  # 0.2: per-document evidence_refs enum
CONFIG_VERSION = "config-0.1"
