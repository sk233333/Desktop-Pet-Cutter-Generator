"""表情别名表（AUTH-03）：只把新名字映射到既有状态或覆盖层键。

边界（硬约束）：
- 只做别名，不新增 STATES，不改 expr_state.py；
- 别名只指向「7 个 STATES」或「5 个覆盖层键」中已存在的值；
- 别名本身不得与既有状态名 / 覆盖层键重名（由测试守卫）。

本模块纯标准库、零第三方依赖，不 import Qt / numpy / cv2，不联网。
"""

from __future__ import annotations

from types import MappingProxyType

# 只读映射：外部拿到的是 MappingProxyType，无法就地改写。
ALIASES = MappingProxyType({
    "happy": "joy",
    "tired": "sleepy",
    "mad": "angry",
    "blue": "sad",
    "bashful": "shy",
})


def normalize(name) -> str | None:
    """别名归一：strip + lower 后查表；非字符串或未命中返回 None。"""
    if not isinstance(name, str):
        return None
    key = name.strip().lower()
    return ALIASES.get(key)


def known_aliases() -> tuple[str, ...]:
    """全部别名，稳定排序，便于 UI / 配置展示与断言。"""
    return tuple(sorted(ALIASES))


def resolve(name, allowed) -> str | None:
    """归一后仅当结果落在 allowed 内才返回，其余一律 None。

    ``allowed`` 为空（None / 空容器）直接 None：不给调用方任何越界机会。
    """
    if not allowed:
        return None
    target = normalize(name)
    if target is None:
        return None
    if isinstance(allowed, str):
        return None
    try:
        return target if target in allowed else None
    except TypeError:
        return None


def dump_table() -> dict[str, str]:
    """别名表的浅副本，供 UI / 配置展示；修改返回值不影响模块内常量。"""
    return dict(ALIASES)
