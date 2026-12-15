"""
Regulator and advisory language for each station's state.

Nearby schools, hospitals and emission sites are deliberately absent: no verified
source is connected, and placeholder counts would look like facts.
"""
from typing import Dict

# State -> (pollution control board, advisory language)
AUTHORITIES = {
    "Bihar": ("BSPCB (Bihar State Pollution Control Board)", "hi"),
    "Delhi": ("DPCC (Delhi Pollution Control Committee)", "hi"),
    "Haryana": ("HSPCB (Haryana State Pollution Control Board)", "hi"),
    "Karnataka": ("KSPCB (Karnataka State Pollution Control Board)", "kn"),
    "Madhya Pradesh": ("MPPCB (Madhya Pradesh Pollution Control Board)", "hi"),
    "Maharashtra": ("MPCB (Maharashtra Pollution Control Board)", "mr"),
    "Punjab": ("PPCB (Punjab Pollution Control Board)", "hi"),
    "Rajasthan": ("RSPCB (Rajasthan State Pollution Control Board)", "hi"),
    "Tamil Nadu": ("TNPCB (Tamil Nadu Pollution Control Board)", "ta"),
    "Uttar Pradesh": ("UPPCB (Uttar Pradesh Pollution Control Board)", "hi"),
    "West Bengal": ("WBPCB (West Bengal Pollution Control Board)", "bn"),
}
# The Graded Response Action Plan is a Delhi-NCR instrument and applies only there.
NCR_CITIES = {"Delhi", "Ghaziabad", "Gurugram"}


def get_station_profile(city: str, state: str) -> Dict[str, str]:
    board, lang = AUTHORITIES.get(state, (f"{state or city} Pollution Control Board", "en"))
    return {"spcb_authority": board, "native_lang": lang,
            "spcb_framework": "GRAP (Graded Response Action Plan)" if city in NCR_CITIES else "NCAP city action plan"}
