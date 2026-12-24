"""Central configuration, verified API endpoints, headers, and macro constants."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
RAW_STOCKS_DIR = DATA_DIR / "raw_stocks"
OUTPUTS_DIR = BASE_DIR / "outputs"
ALERTS_DB_PATH = DATA_DIR / "alerts.db"
MARKET_NEWS_PATH = DATA_DIR / "market_news.parquet"
LIVE_RSS_NEWS_PATH = DATA_DIR / "live_rss_news.parquet"
MODELS_PATH = OUTPUTS_DIR / "models.pkl"

for _d in (DATA_DIR, RAW_STOCKS_DIR, OUTPUTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

ICT_TZ = timezone(timedelta(hours=7))

# Historical ranges: 2019-05-01 warmup so SMA200 / 252D highs are ready on 2020-01-02
ANALYSIS_START_DATE = "2020-01-01"
WARMUP_START_DATE = "2019-05-01"
WARMUP_START_DDMMYYYY = "01/05/2019"
WARMUP_START_TS = int(datetime(2019, 5, 1, tzinfo=timezone.utc).timestamp())

# Verified live endpoints
SSI_VN100_REALTIME_URL = "https://iboard-query.ssi.com.vn/stock/group/VN100"
SSI_STOCK_HIST_URL = "https://iboard-api.ssi.com.vn/statistics/company/ssmi/stock-info"
SSI_FIN_IND_URL = "https://iboard-api.ssi.com.vn/statistics/company/ssmi/finance-indicator"

VCI_VN100_URL = "https://trading.vietcap.com.vn/api/price/symbols/getByGroup?group=VN100"
VCI_PRICE_BOARD_URL = "https://trading.vietcap.com.vn/api/price/symbols/getList"
VCI_COMPANY_URL = "https://iq.vietcap.com.vn/api/iq-insight-service/v1/company/{symbol}"
VCI_FIN_STMT_URL = "https://iq.vietcap.com.vn/api/iq-insight-service/v1/company/{symbol}/financial-statement"

DNSE_INDEX_OHLC_URL = "https://services.entrade.com.vn/chart-api/v2/ohlcs/index"
DNSE_STOCK_OHLC_URL = "https://services.entrade.com.vn/chart-api/v2/ohlcs/stock"

CAFEF_FI_URL = "https://cafef.vn/du-lieu/Ajax/PageNew/FinanceData/fi.ashx"
CAFEF_EVENTS_URL = "https://cafef.vn/du-lieu/Ajax/Events_RelatedNews_New.aspx"
VNDIRECT_NEWS_URL = "https://api-finfo.vndirect.com.vn/v4/news"
VIETNAMBIZ_STOCK_NEWS_URL = "https://vietnambiz.vn/{symbol}.html"
VIETNAMBIZ_STOCK_PAGE_URL = "https://vietnambiz.vn/{symbol}/trang-{page}.html"
DTCK_SEARCH_URL = "https://www.tinnhanhchungkhoan.vn/tim-kiem/"
VNEXPRESS_SEARCH_URL = "https://timkiem.vnexpress.net/"
VCI_AI_NEWS_URL = "https://ai.vietcap.com.vn/api/v3/news_info"

FINANCIAL_NEWS_RSS_FEEDS: list[tuple[str, str, str]] = [
    ("cafef", "CafeF", "https://cafef.vn/thi-truong-chung-khoan.rss"),
    ("cafef", "CafeF", "https://cafef.vn/tai-chinh-ngan-hang.rss"),
    ("cafef", "CafeF", "https://cafef.vn/vi-mo-dau-tu.rss"),
    ("cafef", "CafeF", "https://cafef.vn/doanh-nghiep.rss"),
    ("cafef", "CafeF", "https://cafef.vn/bat-dong-san.rss"),
    ("vietstock", "Vietstock", "https://vietstock.vn/144/chung-khoan.rss"),
    ("vietstock", "Vietstock", "https://vietstock.vn/830/chung-khoan/co-phieu.rss"),
    ("vietstock", "Vietstock", "https://vietstock.vn/761/kinh-te/vi-mo.rss"),
    ("vietstock", "Vietstock", "https://vietstock.vn/737/doanh-nghiep/hoat-dong-kinh-doanh.rss"),
    ("vneconomy", "VnEconomy", "https://vneconomy.vn/chung-khoan.rss"),
    ("vneconomy", "VnEconomy", "https://vneconomy.vn/tai-chinh.rss"),
    ("tinnhanhck", "ĐTCK", "https://www.tinnhanhchungkhoan.vn/rss/chung-khoan-1.rss"),
    ("vnexpress", "VnExpress", "https://vnexpress.net/rss/kinh-doanh.rss"),
    ("tuoitre", "Tuổi Trẻ", "https://tuoitre.vn/rss/kinh-doanh.rss"),
    ("thanhnien", "Thanh Niên", "https://thanhnien.vn/rss/kinh-te.rss"),
]

# Stationary, ticker-precise primary sources used by ML/causal rolling features (2020-2026: 8.2k-10.2k rows/yr)
# Full 26-source archive remains stored in corporate_events.parquet for research and live lookup.
ML_NEWS_SOURCES: tuple[str, ...] = ("cafef", "dtck", "vnexpress")

YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
WORLDBANK_VN_MACRO_URL = (
    "https://api.worldbank.org/v2/country/VNM/indicator/"
    "NY.GDP.MKTP.KD.ZG;FP.CPI.TOTL.ZG;FR.INR.LEND;FM.LBL.BMNY.ZG"
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

SSI_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json",
    "Origin": "https://iboard.ssi.com.vn",
    "Referer": "https://iboard.ssi.com.vn/",
}

VCI_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json",
    "Origin": "https://trading.vietcap.com.vn",
    "Referer": "https://trading.vietcap.com.vn/",
}

DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, text/plain, */*",
}

# Verified SBV refinancing policy rates (2019-2026)
SBV_REFINANCING_RATES: list[tuple[str, float]] = [
    ("2019-01-01", 6.25),
    ("2019-09-16", 6.00),
    ("2020-03-17", 5.00),
    ("2020-05-13", 4.50),
    ("2020-10-01", 4.00),
    ("2022-09-23", 5.00),
    ("2022-10-25", 6.00),
    ("2023-04-03", 5.50),
    ("2023-05-25", 5.00),
    ("2023-06-19", 4.50),
]

SECTOR_VI_MAP = {
    "Financials": "Tài chính / Ngân hàng",
    "Banks": "Ngân hàng",
    "Real Estate": "Bất động sản",
    "Industrials": "Công nghiệp & Xây dựng",
    "Consumer Goods": "Hàng tiêu dùng",
    "Consumer Services": "Dịch vụ tiêu dùng & Bán lẻ",
    "Basic Materials": "Nguyên vật liệu & Thép",
    "Technology": "Công nghệ",
    "Utilities": "Tiện ích (Điện/Nước)",
    "Oil & Gas": "Dầu khí",
    "Health Care": "Y tế & Dược phẩm",
    "Telecommunications": "Viễn thông",
}

VN100_INDICES = ["VNINDEX", "VN100", "VN30", "HNXINDEX"]

# Macro series from Yahoo Finance
YAHOO_MACRO_SYMBOLS = {
    "VND=X": "usdvnd",
    "DX-Y.NYB": "dxy",
    "^TNX": "us10y",
    "^GSPC": "sp500",
    "^VIX": "vix",
    "BZ=F": "brent",
    "GC=F": "gold",
}

# HOSE trading session minutes (ICT): 09:00-11:30 (150m) + 13:00-14:45 (105m) = 255m
HOSE_TOTAL_MINUTES = 255.0

# Signal thresholds & execution guards (3-tier Bottom & Uptrend taxonomy)
BOTTOM_STRONG_THRESHOLD = 70.0
BOTTOM_MEDIUM_THRESHOLD = 66.0
BOTTOM_WEAK_THRESHOLD = 60.0
BOTTOM_WATCH_THRESHOLD = 55.0

UPTREND_STRONG_THRESHOLD = 72.0
UPTREND_MEDIUM_THRESHOLD = 66.0
UPTREND_WEAK_THRESHOLD = 60.0
UPTREND_EARLY_THRESHOLD = 60.0

SIGNAL_TYPES_6 = (
    "UPTREND_STRONG",
    "UPTREND_MEDIUM",
    "UPTREND_WEAK",
    "BOTTOM_STRONG",
    "BOTTOM_MEDIUM",
    "BOTTOM_WEAK",
)
TAKE_PROFIT_SIGNALS = ("TAKE_PROFIT_STRONG", "TAKE_PROFIT_MEDIUM")
HIGH_CONVICTION_SIGNALS = ("UPTREND_STRONG", "BOTTOM_STRONG")
MIN_ADTV_20D_BN = 3.0
STRONG_COOLDOWN_SESSIONS = 5
