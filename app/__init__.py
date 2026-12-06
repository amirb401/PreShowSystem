# Trust the operating system's certificate store (e.g. a company VPN/security proxy that Windows trusts),
# instead of only Python's bundled list. Verification stays fully on.
try:
    import truststore

    truststore.inject_into_ssl()
except ImportError:  # pragma: no cover
    pass
