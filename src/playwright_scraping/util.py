#! /usr/bin/env python3
# coding: utf-8

from __future__ import annotations

import typing

if typing.TYPE_CHECKING:
    import sqlite3

T = typing.TypeVar("T")


def chunks(
    l: typing.Sequence[T],
    n: int,
) -> typing.Generator[typing.Sequence[T], None, None]:
    for i in range(0, len(l), n):
        yield l[i : i + n]


def chunks_gen(
    g: typing.Iterable[T],
    n: int,
) -> typing.Iterator[list[T]]:
    buffer = []
    for item in g:
        buffer.append(item)
        if len(buffer) == n:
            yield buffer
            buffer.clear()
    if buffer:
        yield buffer


def must(v: T | None, msg: str | None = None) -> T:
    assert v is not None, msg
    return v


def is_str_list(
    val: list[object],
) -> typing.TypeGuard[list[str]]:
    return all(isinstance(x, str) for x in val)


def is_int_list(
    val: list[object],
) -> typing.TypeGuard[list[int]]:
    return all(isinstance(x, int) for x in val)


def trim_start(s: str, needle: str) -> str:
    if s.startswith(needle):
        return s[len(needle) :]
    else:
        return s


def trim_end(s: str, needle: str) -> str:
    if s.endswith(needle):
        return s[: -len(needle)]
    else:
        return s


def arg(
    i: int,
    map_func: typing.Callable[[str], T] = str,
) -> T | None:
    import sys

    try:
        v = sys.argv[i]
        return map_func(v)
    except IndexError:
        return None


def print_records(cursor: sqlite3.Cursor) -> list:
    from tabulate import tabulate

    headers = [r[0] for r in cursor.description]

    rows = cursor.fetchall()
    if len(rows) == 0:
        return []

    print(tabulate([list(r) for r in rows], headers=headers, tablefmt="presto"))

    return rows
