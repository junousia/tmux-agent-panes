Keep ledger paths stable. Append migrations without editing released
steps. Open migrations before entering application transactions. Keep
Core calls outside write locks. Exercise legacy fixtures and failed
migration rollback in tests/contract/test_migrations.py.
