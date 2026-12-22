"""Demand Planning Investigation (ADR-028..035): exception detection, typed read-only evidence tools, deterministic
investigation arms, a bounded investigation agent, verification, decision cards and historical replay.

Two isolated data contexts: M5 (forecasting backbone) and FRN (FreshRetailNet-50K training split, an independent real
investigation benchmark). They never share a connection and every output carries its dataset.
"""
