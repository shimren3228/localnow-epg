import os
import sys
import logging
import requests
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# Local Now EPG JSON API URL (NYC DMA 501)
API_URL = (
    "https://data-store-trans-cdn.api.cms.amdvids.com/live/epg/US/website"
    "?program_size=10&dma=501&market=nyNewYorkCity,pbs-wnet,pbs-wnjt,pbs-wliw"
)

OUTPUT_FILE = os.path.join(os.getcwd(), "epg.xml")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def unix_to_xmltv(timestamp):
    """Converts a Unix timestamp (seconds) to XMLTV UTC format."""
    try:
        dt_object = datetime.fromtimestamp(int(float(timestamp)), tz=timezone.utc)
        return dt_object.strftime("%Y%m%d%H%M%S") + " +0000"
    except (ValueError, TypeError, OverflowError) as e:
        logging.error(f"Error converting timestamp '{timestamp}': {e}")
        return None


def create_xmltv(data):
    """Creates an XMLTV ElementTree object mapped to channel slugs."""
    if not isinstance(data, dict) or "channels" not in data or not isinstance(data["channels"], list):
        logging.error("Invalid data structure received from API: 'channels' key missing or not a list.")
        return None

    tv = ET.Element("tv")
    tv.set("generator-info-name", "Local Now EPG Generator")
    tv.set("generator-info-url", "https://github.com")

    seen_channels = set()
    channel_count = 0
    program_count = 0

    for channel in data["channels"]:
        if not isinstance(channel, dict):
            continue

        # Use 'slug' to match your M3U tvg-id values (e.g., 'epg-local-now-nyc')
        channel_id = str(channel.get("slug") or channel.get("_id") or "").strip()
        channel_name = str(channel.get("name") or "Unknown Channel").strip()
        logo_url = str(channel.get("logo") or "").strip()

        if not channel_id:
            logging.warning(f"Skipping channel with missing slug/_id: {channel_name}")
            continue

        # Avoid duplicate <channel> definitions if a channel appears in multiple genres
        if channel_id not in seen_channels:
            channel_elem = ET.SubElement(tv, "channel", id=channel_id)
            ET.SubElement(channel_elem, "display-name").text = channel_name
            if logo_url:
                ET.SubElement(channel_elem, "icon", src=logo_url)
            seen_channels.add(channel_id)
            channel_count += 1

        programs = channel.get("program", [])
        if not isinstance(programs, list):
            continue

        for program in programs:
            if not isinstance(program, dict):
                continue

            start_ts = program.get("starts_at")
            end_ts = program.get("ends_at")
            title = program.get("program_title")
            lang = str(program.get("program_language") or "en").strip()

            if start_ts is None or end_ts is None or not title:
                continue

            if float(start_ts) >= float(end_ts):
                continue

            start_xmltv = unix_to_xmltv(start_ts)
            stop_xmltv = unix_to_xmltv(end_ts)

            if not start_xmltv or not stop_xmltv:
                continue

            prog_elem = ET.SubElement(
                tv,
                "programme",
                start=start_xmltv,
                stop=stop_xmltv,
                channel=channel_id,
            )
            ET.SubElement(prog_elem, "title", lang=lang).text = str(title).strip()

            description = program.get("program_description")
            if description and str(description).strip():
                ET.SubElement(prog_elem, "desc", lang=lang).text = str(description).strip()

            episode_title = program.get("episode_title")
            if episode_title and str(episode_title).strip():
                ET.SubElement(prog_elem, "sub-title", lang=lang).text = str(episode_title).strip()

            prog_img = program.get("image")
            if prog_img and str(prog_img).strip():
                ET.SubElement(prog_elem, "icon", src=str(prog_img).strip())

            program_count += 1

    logging.info(f"Processed {channel_count} unique channels and {program_count} programs.")
    return ET.ElementTree(tv)


def save_xmltv_file(filename, xml_tree):
    """Saves the formatted XMLTV ElementTree to a file."""
    try:
        ET.indent(xml_tree, space="  ", level=0)
        xml_tree.write(filename, encoding="UTF-8", xml_declaration=True)
        logging.info(f"Successfully wrote XMLTV data to {filename}")
    except Exception as e:
        logging.error(f"Error writing XML file '{filename}': {e}")
        sys.exit(1)


def main():
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Origin": "https://localnow.com",
        "Referer": "https://localnow.com",
    }

    logging.info(f"Fetching EPG data from {API_URL}")
    try:
        response = requests.get(API_URL, headers=headers, timeout=45)
        response.raise_for_status()
    except requests.exceptions.RequestException as e:
        logging.error(f"Failed to fetch EPG data: {e}")
        sys.exit(1)

    logging.info(f"Successfully fetched EPG data (Status: {response.status_code})")

    try:
        data = response.json()
    except ValueError as e:
        logging.error(f"Error decoding EPG JSON response: {e}")
        sys.exit(1)

    xmltv_tree = create_xmltv(data)
    if xmltv_tree:
        save_xmltv_file(OUTPUT_FILE, xmltv_tree)
    else:
        logging.error("XMLTV Tree creation failed.")
        sys.exit(1)


if __name__ == "__main__":
    main()
