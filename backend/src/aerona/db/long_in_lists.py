import json
import re
from collections.abc import Sequence
from typing import Any

from sqlalchemy.engine import Connection

LONG_LIST = 500
IN_LIST = re.compile(r"IN \((\?(?:, \?)+)\)")
JSON_LIST = "IN (SELECT value FROM json_each(?))"


def shortened(statement: str, parameters: Sequence[Any]) -> tuple[str, tuple[Any, ...]]:
    values = list(parameters)
    pieces: list[str] = []
    kept: list[Any] = []
    taken = 0
    read = 0
    for match in IN_LIST.finditer(statement):
        before = statement[read : match.start()]
        marks = before.count("?")
        kept.extend(values[taken : taken + marks])
        taken += marks
        count = match.group(1).count("?")
        if count >= LONG_LIST:
            pieces.append(before + JSON_LIST)
            kept.append(json.dumps(values[taken : taken + count]))
        else:
            pieces.append(before + match.group(0))
            kept.extend(values[taken : taken + count])
        taken += count
        read = match.end()
    pieces.append(statement[read:])
    kept.extend(values[taken:])
    return "".join(pieces), tuple(kept)


def widen_long_lists(*sent: Any) -> tuple[str, Any]:
    connection: Connection = sent[0]
    statement: str = sent[2]
    parameters: Any = sent[3]
    executemany: bool = sent[5]
    if executemany or connection.dialect.name != "sqlite" or not isinstance(parameters, (tuple, list)) or len(parameters) < LONG_LIST:
        return statement, parameters
    return shortened(statement, parameters)
