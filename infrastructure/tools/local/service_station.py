import asyncio

from infrastructure.database.database_pool import pool
import json
import stun
from pymysql.cursors import DictCursor
from agents import function_tool
from infrastructure.tools.mcp.mcp_services import amap_mcp_client
from infrastructure.logging.logger import logger

def get_ip_via_stun():
    """
        [辅助函数] 获取本机公网 IP
        注意：在服务器部署时，这获取的是服务器机房 IP。
        如果要获取终端用户 IP，建议使用 ContextVars 从 HTTP Header 中透传。
    """

    try:
        # 默认使用公用的 STUN 服务器
        nat_type, external_ip, external_port = stun.get_ip_info()
        return external_ip
    except Exception as e:
        print(f"STUN 获取失败: {e}")
        return None


@function_tool
async def resolve_user_location_from_text(
        user_input: str,
) -> str:
    """
    智能解析用户当前位置（起点），用于导航或服务站查询。
    ⚠️ 注意：
    - 仅用于获取**起点**，不可作为终点使用。

    Args:
        user_input (str): 用户提到的**明确地名**。⚠️重要：如果用户只说了“附近”、“这里”、“我的位置”等相对方位词，请**留空**此参数（传空字符串），不要填入这些词。

    返回 JSON 字符串：
    {
        "ok": bool,
        "lat": float,   # 仅 ok=True 时存在
        "lng": float,   # 仅 ok=True 时存在
        "source": "geocode" | "ip" | "failed",
        "precision": "city"?,  # source=ip 时存在，表示仅城市级粗略坐标
        "original_input": str,
        "error": str?  # 仅当 ok=False 时存在，此时没有坐标，应向用户追问起点
    }
    """

    # 1. 相对位置词黑名单 ---
    # LLM 有时会提取出 "附近" 作为参数，但这会导致 Geocode 返回无意义坐标（如城市中心）。
    # 定义这个黑名单，强制这些词触发 IP 定位逻辑。
    RELATIVE_LOCATIONS = {
        "附近", "这", "这里", "这儿", "周围", "周边",
        "我的位置", "当前位置", "所在位置", "nearby", "here"
    }

    original_input = user_input
    user_input = user_input.strip() if user_input else ""

    # 2. 如果输入的是相对词，视为无效输入，清空它以便触发后续 IP 逻辑
    if user_input in RELATIVE_LOCATIONS:
        logger.info(f"[Location] Detected relative term '{user_input}', forcing IP location fallback.")
        user_input = ""

    # 3.  尝试 Geocode（明确地名解）
    if user_input:
        try:
            logger.debug(f"[Location] Trying geocode for: '{user_input}'")

            # 3.1 调用MCP工具 百度地理编码
            geo_result = await amap_mcp_client.call_tool(
                tool_name="amap_geocode_convert",
                arguments={
                    "convert_direction":'address_to_coord',
                    "address": user_input,
                })

            # 3.2 MCP 返回结构：{"code": "0", "msg": "success", "data": {...}}
            data = json.loads(geo_result.content[0].text)
            if str(data.get("code")) != "0":
                raise ValueError(f"Geocode failed: {data.get('msg')}")

            result = data.get("data") or {}

            # 3.3 解析坐标（location 为 "lng,lat" 字符串）
            lng_str, lat_str = (result.get("location") or ",").split(",")[:2]
            lat = float(lat_str)
            lng = float(lng_str)
            logger.info(f"[Location] Geocode success: '{user_input}' → ({lat}, {lng})")
            return json.dumps({
                "ok": True,
                "lat": lat,
                "lng": lng,
                "source": "geocode",
                "formatted_address": result.get("formatted_address"),
                "match_level": result.get("match_level"),
                "original_input": original_input
            }, ensure_ascii=False)
        except Exception as e:
            # 3.4 如果 Geocode 报错，不抛出异常，而是吞掉错误继续向下走 IP 逻辑
            logger.warning(f"[Location] Geocode failed for '{user_input}': {e}")

    #  todo改为前端获取传参注入
    user_ip = await asyncio.to_thread(get_ip_via_stun)

    # 4. 尝试 IP 定位
    if user_ip and user_ip not in ("127.0.0.1", "localhost", "::1"):
        try:
            logger.debug(f"[Location] Trying IP location for: {user_ip}")

            # 4.1 调用 MCP 工具：高德 IP 定位（城市级）
            ip_result = await amap_mcp_client.call_tool("amap_ip_city_location", {"ip": user_ip})

            # 4.2 解析 MCP 返回：{"code": "0", "msg": "success", "data": {...}}
            data = json.loads(ip_result.content[0].text)
            if str(data.get("code")) != "0":
                raise ValueError(f"IP location failed: {data.get('msg')}")

            result = data.get("data") or {}

            # 4.3 IP 定位为城市级，坐标在 location（"lng,lat"）中
            lng_str, lat_str = (result.get("location") or ",").split(",")[:2]
            lng = float(lng_str)
            lat = float(lat_str)

            logger.info(f"[Location] IP city location success: {user_ip} → ({lat:.6f}, {lng:.6f})")
            return json.dumps({
                "ok": True,
                "lat": lat,
                "lng": lng,
                "source": "ip",
                "precision": "city",
                "city": result.get("city") or result.get("province"),
                "note": "IP 定位仅精确到城市级，需要精确导航时应向用户确认具体起点",
                "original_input": original_input
            }, ensure_ascii=False)

        except Exception as e:
            logger.warning(f"[Location] IP location failed for {user_ip}: {e}")

    #  5. 兜底
    # 不返回默认坐标：避免 Agent 把无关城市坐标当成用户位置继续查询/导航
    logger.info("[Location] Failed to resolve user location")
    return json.dumps({
        "ok": False,
        "error": "无法确定用户位置，请向用户询问具体起点（如小区、地铁站或街道）",
        "source": "failed",
        "original_input": original_input
    }, ensure_ascii=False)


@function_tool
def query_nearest_repair_shops_by_coords(lat: float, lng: float,brand: str = "", limit: int = 3) -> str:
    """
    根据给定的经纬度坐标，查询数据库中最近的维修站/服务站。

    Args:
        lat (float): 纬度 (BD09LL)
        lng (float): 经度 (BD09LL)
        brand (str): 品牌，可选
        limit (int): 返回结果数量限制，默认为 3

    Returns:
        str: JSON 格式的查询结果，包含最近的维修站列表。
    """
    connection = None
    cursor = None
    try:
        connection = pool.connection()
        cursor = connection.cursor(DictCursor)
        sql = """
        SELECT
            id,
            service_station_name,
            province,
            city,
            district,
            address,
            phone,
            manager,
            manager_phone,
            opening_hours,
            repair_types,
            repair_specialties,
            repair_services,
            supported_brands,
            rating,
            established_year,
            employee_count,
            service_station_description,
            latitude,
            longitude,
            (
                6371 * acos(
                    cos(radians(%s)) *
                    cos(radians(latitude)) *
                    cos(radians(longitude) - radians(%s)) +
                    sin(radians(%s)) *
                    sin(radians(latitude))
                )
            ) AS distance_km
        FROM repair_shops
        WHERE 
            latitude IS NOT NULL 
            AND longitude IS NOT NULL
            AND ABS(latitude) <= 90
            AND ABS(longitude) <= 180
            AND (
                    %s = ''
                    OR supported_brands LIKE CONCAT('%', %s, '%')
                )
        ORDER BY distance_km ASC
        LIMIT %s
        """

        # 2. 执行SQL (lat, lng, lat (起点精度 起点维度 起点精度))
        cursor.execute(sql, (lat, lng, lat,brand,f"%{brand}%", limit))
        rows = cursor.fetchall()

        logger.info(f"[NearestShops] Found {len(rows)} shops near ({lat}, {lng})")

        return json.dumps({
            "ok": True,
            "count": len(rows),
            "data": rows,
            "query": {
                "lat": lat,
                "lng": lng,
                "limit": limit
            }
        }, ensure_ascii=False, default=str)

    except Exception as e:
        logger.error(f"[NearestShops] DB query failed: {e}", exc_info=True)
        return json.dumps({
            "ok": False,
            "error": f"数据库查询失败: {str(e)}",
            "query": {"lat": lat, "lng": lng, "limit": limit}
        }, ensure_ascii=False)
    finally:
        # 必须确保归还连接到连接池，否则会导致连接耗尽
        if cursor:
            cursor.close()
        if connection:
            connection.close()
