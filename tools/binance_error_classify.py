from typing import NamedTuple


class ErrorClass(NamedTuple):
    category: str
    hint: str
    is_retryable: bool
    recommended_risk_mode: str


def classify_error(msg: str) -> ErrorClass:
    m = (msg or "").strip()
    up = m.upper()

    if "418" in up or "AUTO-BANNED" in up or "IP BAN" in up or "BANNED" in up:
        return ErrorClass("IP_BAN", "限频后继续请求导致 IP 封禁（418），必须立刻停打并退避", False, "HALT")
    if "403" in up and "WAF" in up:
        return ErrorClass("WAF_LIMIT", "触发 WAF/风控拦截（403），需要降频/更换出口/检查代理", False, "HALT")

    if "RESTRICTED LOCATION" in up or "ELIGIBILITY" in up or "451" in up:
        return ErrorClass("NETWORK_RESTRICTED", "出口网络/地域被交易所限制（常见 451）", False, "HALT")
    if "-2015" in up or "INVALID API-KEY" in up or "UNAUTHORIZED" in up:
        return ErrorClass("AUTH", "密钥无效/权限不足/IP 白名单/账户类型不匹配", False, "HALT")
    if "-1022" in up or "INVALID_SIGNATURE" in up:
        return ErrorClass("INVALID_SIGNATURE", "签名规则/编码顺序可能变化，或 SDK 版本不兼容", False, "HALT")
    if "-1021" in up or "TIMESTAMP" in up:
        return ErrorClass("TIME_SKEW", "时间不同步/recvWindow 太小/本机时钟问题", False, "HALT")

    if "-4120" in up:
        return ErrorClass("STOP_ORDER_INCOMPATIBLE", "条件单/止损相关参数或接口发生变化（如 -4120），必须止血并先完成官方对齐/兼容性修复", False, "HALT")

    if "-1008" in up or "SYSTEM-LEVEL PROTECTION" in up or "REQUEST THROTTLED" in up:
        return ErrorClass("SYSTEM_THROTTLED", "系统级保护节流（-1008），降并发并退避；止血类请求应优先", True, "ONLY_REDUCE")
    if "503" in up and "UNKNOWN" in up and "ERROR" in up:
        return ErrorClass("EXECUTION_UNKNOWN", "503 可能为执行状态未知：先查单/WS确认，避免重复下单", True, "ONLY_REDUCE")
    if "SERVICE UNAVAILABLE" in up and ("503" in up or "UNAVAILABLE" in up):
        return ErrorClass("SERVICE_UNAVAILABLE", "服务不可用（503），退避重试", True, "ONLY_REDUCE")

    if "-1015" in up or "429" in up or "TOO MANY REQUESTS" in up:
        return ErrorClass("RATE_LIMIT", "触发限频，需要退避与降低频率", True, "ONLY_REDUCE")
    if "TIMED OUT" in up or "TIMEOUT" in up:
        return ErrorClass("NETWORK_TIMEOUT", "网络超时/不通", True, "ONLY_REDUCE")
    if "NAME OR SERVICE NOT KNOWN" in up or "DNS" in up or "GETADDRINFO" in up:
        return ErrorClass("NETWORK_DNS", "DNS/解析失败", True, "ONLY_REDUCE")
    if "CONNECTION" in up and ("REFUSED" in up or "RESET" in up):
        return ErrorClass("NETWORK_CONNECTION", "连接被拒/被重置（代理/防火墙）", True, "ONLY_REDUCE")

    if "-2013" in up or "ORDER DOES NOT EXIST" in up:
        return ErrorClass("ORDER_NOT_EXIST", "订单不存在（-2013）", False, "NORMAL")
    if "-2019" in up or "INSUFFICIENT BALANCE" in up:
        return ErrorClass("INSUFFICIENT_BALANCE", "余额不足（-2019）", False, "NORMAL")
    if "-1013" in up:
        return ErrorClass("FILTER", "精度/过滤器不满足（tickSize/stepSize/minQty）", False, "NORMAL")
    if "-1100" in up or "ILLEGAL CHARS" in up:
        return ErrorClass("PARAM", "参数格式错误", False, "NORMAL")

    return ErrorClass("UNKNOWN", "未知错误，保留原始报错排查", False, "ONLY_REDUCE")
