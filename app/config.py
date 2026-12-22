import os
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.environ["DATABASE_URL"]
MIN_PER_KM = float(os.getenv("MIN_PER_KM", "2.5"))          # travel minutes per km
SIM_SPEED = float(os.getenv("SIM_SPEED", "30"))             # order simulator: 30x faster than real time
CONFIRM_TTL_SECONDS = int(os.getenv("CONFIRM_TTL_SECONDS", "300"))
HIGH_VALUE_LIMIT = 2000                                      # rupees: ask again above this
MAX_QTY_PER_LINE = 50