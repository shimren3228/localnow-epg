from datetime import datetime, timezone
import logging
import os
import re
import xml.etree.ElementTree as ET
import requests

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)

OUTPUT_FILE = os.path.join(os.getcwd(), "epg.xml.gz")

M3U_URL = "".join(["ht", "tps://", "www.", "apsattv", ".com/", "localnow.m3u"])
BASE_EPG_API = "".join([
    "ht",
    "tps://",
    "data-store-trans-cdn",
    ".api.cms.",
    "amdvids",
    ".com/live/epg/US/website",
])

HEADERS = {
    "Accept": "application/json",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Origin": "".join(["ht", "tps://", "localnow", ".com"]),
    "Referer": "".join(["ht", "tps://", "localnow", ".com/"]),
}


def parse_timestamp_to_xmltv(val):
  """Handles Unix timestamps (sec/ms) OR ISO-8601 strings."""
  if val is None:
    return None
  try:
    ts = float(val)
    if ts > 10**11:
      ts /= 1000.0
    dt_obj = datetime.fromtimestamp(ts, tz=timezone.utc)
    return dt_obj.strftime("%Y%m%d%H%M%S") + " +0000"
  except (ValueError, TypeError, OverflowError):
    pass

  if isinstance(val, str):
    clean = val.strip().replace("Z", "+00:00")
    try:
      dt_obj = datetime.fromisoformat(clean)
      if dt_obj.tzinfo is None:
        dt_obj = dt_obj.replace(tzinfo=timezone.utc)
      else:
        dt_obj = dt_obj.astimezone(timezone.utc)
      return dt_obj.strftime("%Y%m%d%H%M%S") + " +0000"
    except ValueError:
      pass
  return None


def fetch_m3u_channels(session):
  """Returns dict of tvg-id -> {name, logo} and lookup by normalized name."""
  m3u_by_id = {}
  m3u_by_name = {}
  try:
    res = session.get(M3U_URL, timeout=20)
    res.raise_for_status()
    for line in res.text.splitlines():
      if line.startswith("#EXTINF:"):
        name = line.rsplit(",", 1)[-1].strip() if "," in line else ""
        tvg_id_match = re.search(r'tvg-id="([^"]*)"', line)
        logo_match = re.search(r'tvg-logo="([^"]*)"', line)
        ch_id = tvg_id_match.group(1).strip() if tvg_id_match else name
        logo = logo_match.group(1).strip() if logo_match else ""
        if ch_id:
          m3u_by_id[ch_id] = {"name": name or ch_id, "logo": logo}
        if name:
          m3u_by_name[name.lower()] = ch_id
    sample_ids = list(m3u_by_id.keys())[:5]
    logging.info(
        f"Loaded {len(m3u_by_id)} M3U channels. Sample tvg-ids: {sample_ids}"
    )
  except Exception as e:
    logging.warning(f"Could not fetch M3U: {e}")
  return m3u_by_id, m3u_by_name


def build_xmltv():
  session = requests.Session()
  session.headers.update(HEADERS)

  m3u_by_id, m3u_by_name = fetch_m3u_channels(session)

  # Single request returns all 551 channels
  params = {"program_size": 24, "dma": "524"}
  res = session.get(BASE_EPG_API, params=params, timeout=30)
  res.raise_for_status()
  data = res.json()
  channels = data.get("channels", []) if isinstance(data, dict) else data
  logging.info(f"Retrieved {len(channels)} channels from Local Now EPG API.")

  channels_map = {}
  programs_set = set()
  programs_list = []

  for ch in channels:
    if not isinstance(ch, dict):
      continue

    api_slug = str(ch.get("slug") or "").strip()
    api_id = str(ch.get("_id") or "").strip()
    ch_name = str(ch.get("name") or api_slug or api_id).strip()
    logo = str(ch.get("logo") or ch.get("poster") or "").strip()

    # Match API channel to the exact tvg-id used in apsattv's M3U
    if api_slug in m3u_by_id:
      ch_id = api_slug
    elif api_id in m3u_by_id:
      ch_id = api_id
    elif ch_name.lower() in m3u_by_name:
      ch_id = m3u_by_name[ch_name.lower()]
    else:
      ch_id = api_slug or api_id

    if not ch_id:
      continue

    if ch_id not in channels_map:
      channels_map[ch_id] = {"name": ch_name, "logo": logo}

    programs = ch.get("program") or []
    for prog in programs:
      if not isinstance(prog, dict):
        continue

      start_str = parse_timestamp_to_xmltv(prog.get("starts_at"))
      end_str = parse_timestamp_to_xmltv(prog.get("ends_at"))
      if not start_str or not end_str:
        continue

      title = str(prog.get("program_title") or "Live TV").strip()
      desc = str(prog.get("program_description") or "").strip()
      ep_title = str(prog.get("episode_title") or "").strip()

      prog_key = (ch_id, start_str, title)
      if prog_key in programs_set:
        continue
      programs_set.add(prog_key)

      programs_list.append({
          "channel": ch_id,
          "start": start_str,
          "stop": end_str,
          "title": title,
          "sub_title": ep_title,
          "desc": desc,
      })

  # Ensure any remaining M3U channels still have a <channel> entry
  for ch_id, info in m3u_by_id.items():
    if ch_id not in channels_map:
      channels_map[ch_id] = info

  tv = ET.Element(
      "tv",
      {
          "generator-info-name": "Local Now All-Channels EPG Generator",
          "generator-info-url": "".join(["ht", "tps://", "localnow", ".com"]),
      },
  )

  for ch_id in sorted(channels_map.keys()):
    info = channels_map[ch_id]
    ch_el = ET.SubElement(tv, "channel", id=ch_id)
    dn_el = ET.SubElement(ch_el, "display-name")
    dn_el.text = info["name"]
    if info["logo"]:
      ET.SubElement(ch_el, "icon", src=info["logo"])

  for prog in programs_list:
    p_el = ET.SubElement(
        tv,
        "programme",
        start=prog["start"],
        stop=prog["stop"],
        channel=prog["channel"],
    )
    t_el = ET.SubElement(p_el, "title", lang="en")
    t_el.text = prog["title"]
    if prog["sub_title"]:
      st_el = ET.SubElement(p_el, "sub-title", lang="en")
      st_el.text = prog["sub_title"]
    if prog["desc"]:
      d_el = ET.SubElement(p_el, "desc", lang="en")
      d_el.text = prog["desc"]

  ET.indent(tv, space="  ", level=0)
  tree = ET.ElementTree(tv)
  tree.write(OUTPUT_FILE, encoding="utf-8", xml_declaration=True)
  logging.info(
      f"Done! Wrote {len(channels_map)} channels and {len(programs_list)}"
      f" programs to {OUTPUT_FILE}."
  )


if __name__ == "__main__":
  build_xmltv()
