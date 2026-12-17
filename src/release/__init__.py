"""Release tooling run by .github/workflows/deploy-gcp.yml (ADR-0045).

Not imported by the application. Standard library only, so the deploy job can
run it with a bare Python interpreter and no dependency install.
"""
