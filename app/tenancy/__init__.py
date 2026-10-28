"""Tenancy package: maps the client id from a verified token to the data source it may query.

Modules in this package:
    - ``data_source``: ``DataSourceResolver`` interface, the single-database resolver that refuses
      clients which are not configured, and ``get_data_source_resolver``.
"""
