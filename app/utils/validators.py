import re

# def is_valid_usdt_address(address: str) -> bool:
#     # Legacy P2PKH or P2SH or Bech32
#     return re.match(r'^(1|3|bc1)[a-zA-HJ-NP-Z0-9]{25,39}$', address) is not None

#___________________________________________________________________________________________

def is_valid_email(email: str) -> bool:
    # Only allow .com or .ir domains with basic local-part validation
    return re.match(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.(com|ir)$", email) is not None