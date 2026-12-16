"""查询已公开的水鱼 B50。用法：python maimai_lookup.py <qq|username> <value>。"""

import asyncio
import math
import re
import sys

import requests


B50_URL = "https://www.diving-fish.com/api/maimaidxprober/query/player"


class B50LookupError(Exception):
    """可安全展示给用户的查分错误，不含请求参数或上游响应原文。"""


def build_query(identifier_type, identifier_value):
    value = str(identifier_value).strip()
    if identifier_type == "qq":
        if not re.fullmatch(r"[1-9][0-9]{0,19}", value):
            raise B50LookupError("请输入正确的 QQ 号。")
        return {"qq": value, "b50": True}
    if identifier_type == "username" and value and not any(ord(c) < 32 for c in value):
        return {"username": value, "b50": True}
    raise B50LookupError("请提供 QQ 号或水鱼用户名。")


def normalize_response(payload):
    def finite(value):
        return type(value) in (int, float) and math.isfinite(value)

    def get_charts(key, limit):
        rows = charts.get(key)
        if not isinstance(rows, list) or len(rows) > limit:
            raise B50LookupError("水鱼返回的 B50 格式不正确。")
        result = []
        for row in rows:
            if (not isinstance(row, dict) or not isinstance(row.get("title"), str)
                    or type(row.get("ra")) is not int or not finite(row.get("achievements"))):
                raise B50LookupError("水鱼返回的 B50 格式不正确。")
            result.append({
                "title": row["title"],
                "level": row.get("level"),
                "level_value": row.get("ds"),
                "achievements": row["achievements"],
                "dx_rating": row["ra"],
                "dx_score": row.get("dxScore"),
                "fc": row.get("fc"),
                "fs": row.get("fs"),
                "type": row.get("type"),
                "level_index": row.get("level_index"),
                "song_id": row.get("song_id"),
                "play_count": None,
            })
        return result

    if not isinstance(payload, dict) or type(payload.get("rating")) is not int:
        raise B50LookupError("水鱼返回的 B50 格式不正确。")
    charts = payload.get("charts")
    if not isinstance(charts, dict):
        raise B50LookupError("水鱼返回的 B50 格式不正确。")

    # 在 B50 响应里 sd/dx 指旧曲/新曲分组，不是谱面 SD/DX 类型。
    # 原样保留水鱼排位，不查本地曲库，也不再重新计算单谱 Rating。
    b35, b15 = get_charts("sd", 35), get_charts("dx", 15)
    return {
        "name": payload.get("username") or payload.get("nickname") or "玩家",
        "nickname": payload.get("nickname") or payload.get("username") or "玩家",
        "rating": payload["rating"],
        "additional_rating": payload.get("additional_rating"),
        "plate": payload.get("plate"),
        "b35_rating": sum(row["dx_rating"] for row in b35),
        "b15_rating": sum(row["dx_rating"] for row in b15),
        "b35": b35,
        "b15": b15,
    }


def query_player(identifier_type, identifier_value):
    body = build_query(identifier_type, identifier_value)
    try:
        response = requests.post(B50_URL, json=body, timeout=(5, 15), allow_redirects=False)
    except requests.RequestException:
        raise B50LookupError("暂时无法连接水鱼查分器，请稍后再试。") from None
    errors = {
        400: "未找到对应的水鱼账号，请检查 QQ 号或用户名。",
        403: "该账号不允许公开查询成绩（隐私设置或尚未同意用户协议）。",
        429: "水鱼查询过于频繁，请稍后再试。",
    }
    if response.status_code != 200:
        raise B50LookupError(errors.get(response.status_code, "水鱼查分暂不可用，请稍后再试。"))
    try:
        result = response.json()
    except ValueError:
        raise B50LookupError("水鱼返回的 B50 格式不正确。") from None
    return normalize_response(result)


async def lookup_player(developer_token, identifier_type, identifier_value):
    """兼容旧的异步调用签名。旧 Token 不读取、不显示、不发送。"""
    return await asyncio.to_thread(query_player, identifier_type, identifier_value)


def format_player_text(data):
    def line(value):
        return " ".join(str(value).splitlines())

    lines = [
        f"🎵 **{line(data['nickname'])}**（{line(data['name'])}）",
        f"⭐ 总 Rating: **{data['rating']}** (B35: {data['b35_rating']} + B15: {data['b15_rating']})",
    ]
    if data.get("plate"):
        lines.append(f"🏅 当前姓名框: {line(data['plate'])}")
    for bucket, title in (("b35", "B35 (旧曲) TOP5"), ("b15", "B15 (新曲) TOP5")):
        lines += ["", f"**{title}:**"]
        if not data[bucket]:
            lines.append("  暂无成绩")
        for i, score in enumerate(data[bucket][:5], 1):
            level = score["level_value"] if score["level_value"] is not None else score["level"]
            badges = " ".join(line(score[k]).upper() for k in ("fc", "fs") if score[k])
            suffix = f" {badges}" if badges else ""
            lines.append(
                f"  {i}. {line(score['title'])} [Lv.{line(level)}] - "
                f"{score['achievements']}% - {score['dx_rating']} Rating{suffix}"
            )
    return "\n".join(lines)


def main(args=None):
    args = list(sys.argv[1:] if args is None else args)
    if len(args) == 3 and args[1] in ("qq", "username"):
        # 兼容旧 CLI 的首个参数，但绝不把它传给请求或输出。
        args = args[1:]
    if len(args) != 2 or args[0] not in ("qq", "username"):
        print("用法: python maimai_lookup.py <qq|username> <value>", file=sys.stderr)
        return 2
    try:
        print(format_player_text(query_player(*args)))
    except B50LookupError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
