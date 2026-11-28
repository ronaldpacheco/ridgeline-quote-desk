"""Pipeline stages. Each module exposes `run(...)` and is exposed as a CLI entrypoint in cli.py.

0 setup_vsi -> 1 trigger -> 2 extract -> 3 validate -> 4 search -> 5 rag (fallback)
-> 6 pre_review -> 7 build_quote -> 8 hold_review
"""
