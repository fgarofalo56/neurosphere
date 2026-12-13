"""Port factories of the postgres adapters, one module per owner.

Importing this package, or any ``register`` function in it, loads no vendor SDK: every factory
imports its store on first use.
"""
