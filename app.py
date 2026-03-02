import streamlit as st
import pandas as pd
import requests
import os
import io
from dotenv import load_dotenv

load_dotenv()
API_ENDPOINT = "https://api.shipwise.com/api/v1/Rate"
TOKEN = os.getenv("SHIPWISE_API_TOKEN")

INT_SERVICE_IDS = {
    "DHL Packet International": "D72",
    "DHL Parcel Intl Standard": "D86",
    "USPS First Class Intl": "P60",
    "USPS Priority Mail Intl": "P63",
    "UPS Worldwide Expedited": "U80"
}

DOM_SERVICE_IDS = {
    "USPS Ground Advantage (under 1 lb)": "P01",
    "USPS Ground Advantage": "P43",
    "DHL SM LWP Expedited": "D01",
    "DHL SM LWP Ground": "D32",
    "DHL SM LWP Expedited Max": "D20",
    "DHL SM Parcel Expedited Max": "D40",
    "DHL SM Parcel Expedited": "D43",
    "USPS Priority Mail": "P03",
    "UPS SurePost Negotiated Only": "U46",
    "USPS Priority Flat Rate Envelope": "P05",
    "FedEx Ground": "F92",
    "FedEx Home Delivery": "F90",
    "FedEx Ground Economy Parcel Select": "SmartPostParcel",
    "UPS Ground": "U11",
    "USPS Priority Medium Flat Rate Box": "P07"
}

TRANSIT_OVERRIDES = {
    "U46": {"business_days": "2 days", "delivery_days": "7 days"},
    "D86": {"business_days": "4 - 14 days", "delivery_days": "Varies"},
    "U80": {"business_days": "3 days", "delivery_days": "7 days"},
}

# ── helpers ──────────────────────────────────────────────────────────────────

def build_packages(row, mode):
    customs_value = float(row.get("customs_value", 10.0)) if mode == "International" else 0.0
    country_of_mfg = str(row.get("country_of_mfg", "US")) if mode == "International" else "US"
    weight = float(row["weight"])
    length = float(row["length"])
    width  = float(row["width"])
    height = float(row["height"])

    pkg = {
        "totalWeight": weight,
        "packaging": {"length": length, "width": width, "height": height, "weight": 0.1, "cost": 1.0},
        "customs": {
            "contentsDescription": "Merchandise",
            "originCountry": country_of_mfg,
            "customsTag": "Merchandise",
            "items": [{
                "sku": "SKU123", "description": "Merchandise", "qty": 1,
                "value": customs_value, "weight": 0.1, "harmCode": "4901.04",
                "countryOfMfg": country_of_mfg
            }]
        },
        "items": [{
            "marketSku": "SKU-ITEM", "marketTitle": "Merchandise", "orderedQty": 1,
            "unitPrice": customs_value, "weight": max(weight - 0.1, 0.01),
            "originCountry": country_of_mfg, "harmCode": "4901.04",
            "customsDescription": "Merchandise", "customsDeclaredValue": customs_value,
            "length": length, "width": width, "height": height
        }],
        "value": customs_value
    }
    return [pkg]


def fetch_rate(row, rate_id, mode, headers):
    try:
        payload = {
            "clientId": 307439,
            "ratingOptionId": rate_id,
            "addressVerification": True,
            "avsType": 0,
            "profileId": 7006216,
            "from": {
                "name": "Test", "company": "",
                "address1": "1224 Exposition Way",
                "city": "San Diego", "postalCode": "92154",
                "state": "CA", "countryCode": "US",
                "countryName": "United States",
                "phone": "5033314000", "email": "testEmployee@bigals.com"
            },
            "to": {
                "name": "BULK QUOTE", "company": "",
                "address1": str(row.get("address1", "")),
                "city": str(row.get("city", "")),
                "postalCode": str(row["postal_code"]),
                "state": str(row.get("state", "")),
                "countryCode": str(row["country"]),
                "phone": " ", "email": "testEmployee@bigals.com"
            },
            "packages": build_packages(row, mode)
        }

        resp = requests.post(API_ENDPOINT, json=payload, headers=headers, timeout=15)
        data = resp.json()
        shipment = data["shipmentItems"][0]
        selected = shipment["selectedRate"]
        price = float(selected["tertiaryRateType"]["value"])
        override = TRANSIT_OVERRIDES.get(rate_id)
        if override:
            business_days = override["business_days"]
            delivery_days = override["delivery_days"]
        else:
            business_days = selected["transitTime"]["businessDays"]
            delivery_days = selected["transitTime"]["estimatedDelivery"]
        return price, business_days, delivery_days, None
    except Exception as e:
        return None, None, None, str(e)


# ── UI ───────────────────────────────────────────────────────────────────────

st.logo("3plwinner-logo.png", size="large", link="https://3plwinner.com")
st.title("📦 Bulk Shipping Rate Analysis")

mode = st.radio("Shipping Mode", ["Domestic", "International"], horizontal=True)
service_ids = DOM_SERVICE_IDS if mode == "Domestic" else INT_SERVICE_IDS

selected_service = st.selectbox("Select Service to Rate", list(service_ids.keys()))
rate_id = service_ids[selected_service]

st.markdown("---")
st.subheader("Upload Shipments CSV")

with st.expander("📋 Required CSV Columns"):
    cols = ["address1", "city", "state", "postal_code", "country", "weight", "length", "width", "height"]
    if mode == "International":
        cols += ["customs_value", "country_of_mfg"]
    st.write(", ".join(f"`{c}`" for c in cols))
    st.caption("Column names are case-insensitive. Extra columns are preserved in the download.")

uploaded = st.file_uploader("Upload CSV", type=["csv"])

if uploaded:
    df_raw = pd.read_csv(uploaded)
    df_raw.columns = df_raw.columns.str.strip().str.lower().str.replace(" ", "_")

    required = ["postal_code", "country", "weight", "length", "width", "height"]
    missing = [c for c in required if c not in df_raw.columns]
    if missing:
        st.error(f"Missing required columns: {', '.join(missing)}")
        st.stop()

    st.success(f"Loaded {len(df_raw)} shipments.")
    st.dataframe(df_raw.head(), use_container_width=True)

    if st.button(f"▶ Run Bulk Rating — {selected_service}"):
        headers = {"Authorization": f"Bearer {TOKEN}", "accept": "application/json"}

        prices, biz_days, del_days, errors = [], [], [], []

        progress = st.progress(0, text="Rating shipments...")
        total = len(df_raw)

        for i, (_, row) in enumerate(df_raw.iterrows()):
            price, bd, dd, err = fetch_rate(row, rate_id, mode, headers)
            prices.append(f"${price:,.2f}" if price is not None else "—")
            biz_days.append(bd or "—")
            del_days.append(dd or "—")
            errors.append(err or "")
            progress.progress((i + 1) / total, text=f"Rating shipment {i+1} of {total}...")

        progress.empty()

        df_result = df_raw.copy()
        df_result["Quoted Service"]  = selected_service
        df_result["Price"]           = prices
        df_result["Business Days"]   = biz_days
        df_result["Estimated Delivery"] = del_days
        df_result["Error"]           = errors

        # ── display ──
        st.header("🚚 Bulk Rate Results")

        success_count = sum(1 for p in prices if p != "—")
        fail_count    = total - success_count
        c1, c2, c3 = st.columns(3)
        c1.metric("Total Shipments", total)
        c2.metric("Quoted Successfully", success_count)
        c3.metric("Failed / Errors", fail_count)

        # Numeric prices for styling
        df_display = df_result.copy()
        styled = df_display.style.apply(
            lambda row: ["background-color: #4E2020" if row["Error"] else "" for _ in row],
            axis=1
        )
        st.dataframe(styled, hide_index=True, use_container_width=True)

        if fail_count:
            st.warning(f"{fail_count} shipment(s) failed. Check the **Error** column for details.")

        st.write("⚠️ *Rates may vary based on additional factors not considered in this tool.*")

        # ── download ──
        csv_out = df_result.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="⬇️ Download Results as CSV",
            data=csv_out,
            file_name=f"bulk_rates_{selected_service.replace(' ', '_')}.csv",
            mime="text/csv"
        )