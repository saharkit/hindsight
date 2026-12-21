"""Exercise callback lifecycle against real PostgreSQL transactions."""

import uuid

import asyncpg
import pytest
import pytest_asyncio

from hindsight_api.engine.db.base import NestedTransactionError, TransactionRetryExhaustedError
from hindsight_api.engine.db.postgresql import PostgreSQLBackend


@pytest_asyncio.fixture
async def callback_backend(pg0_db_url):
    """Provide a real pool without loading engine services."""
    backend = PostgreSQLBackend()
    await backend.initialize(pg0_db_url, min_size=1, max_size=2)
    try:
        yield backend
    finally:
        await backend.shutdown()


@pytest.mark.asyncio
async def test_serialization_failure_replays_whole_callback(callback_backend):
    """L6: catch driver aborts escaping instead of rerunning reads and writes."""
    attempts = []
    wrappers = []

    async def work(conn):
        wrappers.append(conn)
        attempts.append(await conn.fetchval("SELECT current_setting('transaction_isolation')"))
        if len(attempts) == 1:
            await conn.execute("DO $$ BEGIN RAISE EXCEPTION 'abort' USING ERRCODE = '40001'; END $$")
        return len(attempts)

    result = await callback_backend.run_transaction(work, operation_id=str(uuid.uuid4()))
    assert result == 2
    assert attempts == ["serializable", "serializable"]
    assert wrappers[0] is not wrappers[1]


@pytest.mark.asyncio
async def test_deadlock_replays_whole_callback(callback_backend):
    """L6: catch exclusion of the approved deadlock SQLSTATE from replay."""
    attempts = 0

    async def work(conn):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            await conn.execute("DO $$ BEGIN RAISE EXCEPTION 'deadlock' USING ERRCODE = '40P01'; END $$")
        return attempts

    assert await callback_backend.run_transaction(work, operation_id=str(uuid.uuid4())) == 2


@pytest.mark.asyncio
async def test_constraint_failure_is_not_retried(callback_backend):
    """L6: catch broad driver-error retry masking a nonretryable constraint."""
    attempts = 0

    async def work(conn):
        nonlocal attempts
        attempts += 1
        await conn.execute("DO $$ BEGIN RAISE EXCEPTION 'constraint' USING ERRCODE = '23505'; END $$")

    with pytest.raises(asyncpg.UniqueViolationError):
        await callback_backend.run_transaction(work, operation_id=str(uuid.uuid4()))
    assert attempts == 1


@pytest.mark.asyncio
async def test_legacy_savepoint_behavior_is_preserved(callback_backend):
    """L6: catch callback nesting guards accidentally disabling legacy savepoints."""
    async with callback_backend.transaction() as conn:
        with pytest.raises(ValueError):
            async with conn.transaction():
                raise ValueError("rollback savepoint")
        assert await conn.fetchval("SELECT 1") == 1


@pytest.mark.asyncio
async def test_callback_savepoint_rejected_before_sql(callback_backend):
    """L6: catch savepoint creation inside a callback and loss of outer usability."""

    async def work(conn):
        with pytest.raises(NestedTransactionError):
            async with conn.transaction():
                pytest.fail("nested body must not run")
        return await conn.fetchval("SELECT 42")

    assert await callback_backend.run_transaction(work, operation_id=str(uuid.uuid4())) == 42


@pytest.mark.asyncio
async def test_nested_callback_rejected_before_acquisition(callback_backend):
    """L6: catch logical-context nesting bypass through a different backend object."""
    other = PostgreSQLBackend()

    async def inner(conn):
        pytest.fail("inner work must not run")

    async def outer(conn):
        with pytest.raises(NestedTransactionError):
            await other.run_transaction(inner, operation_id=str(uuid.uuid4()))
        with pytest.raises(NestedTransactionError):
            async with other.transaction():
                pytest.fail("nested transaction must not run")
        return await conn.fetchval("SELECT 7")

    assert await callback_backend.run_transaction(outer, operation_id=str(uuid.uuid4())) == 7


@pytest.mark.asyncio
async def test_retry_attempt_limit(callback_backend):
    """L6: catch an unbounded abort retry or an incorrect public exhaustion result."""

    async def work(conn):
        await conn.execute("DO $$ BEGIN RAISE EXCEPTION 'abort' USING ERRCODE = '40001'; END $$")

    operation_id = str(uuid.uuid4())
    with pytest.raises(TransactionRetryExhaustedError) as raised:
        await callback_backend.run_transaction(work, operation_id=operation_id)
    assert raised.value.attempt_count == 5
    assert raised.value.reason == "attempt_limit"
    assert raised.value.operation_id == operation_id
