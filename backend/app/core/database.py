import os
from sqlalchemy import create_engine, Column, Integer, Float, String, DateTime, ForeignKey, event, UniqueConstraint
from sqlalchemy.orm import declarative_base, sessionmaker, relationship

db_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{os.path.join(db_dir, 'geobreathe.db')}"

# Enable multi-threaded check exemption and a 30-second busy timeout
engine = create_engine(
    DATABASE_URL, 
    connect_args={"check_same_thread": False, "timeout": 30}
)

# Set WAL mode on SQLite connection to allow concurrent reads/writes
@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class Station(Base):
    __tablename__ = "stations"
    id = Column(String, primary_key=True, index=True)
    name = Column(String, index=True)
    city = Column(String, index=True)
    state = Column(String)
    latitude = Column(Float)
    longitude = Column(Float)
    elevation = Column(Float)
    station_type = Column(String)
    installation_date = Column(DateTime, nullable=True)
    available_pollutants = Column(String)  # Comma-separated
    quality_score = Column(Float, default=0.0)
    
    readings = relationship("StationReading", back_populates="station", cascade="all, delete-orphan")

class StationReading(Base):
    __tablename__ = "station_readings"
    __table_args__ = (UniqueConstraint('station_id', 'timestamp', name='_station_timestamp_uc'),)
    id = Column(Integer, primary_key=True, index=True)
    station_id = Column(String, ForeignKey("stations.id"), index=True)
    timestamp = Column(DateTime, index=True)
    pm25 = Column(Float, nullable=True)
    pm10 = Column(Float, nullable=True)
    no2 = Column(Float, nullable=True)
    so2 = Column(Float, nullable=True)
    o3 = Column(Float, nullable=True)
    co = Column(Float, nullable=True)
    temp = Column(Float, nullable=True)
    humidity = Column(Float, nullable=True)
    surface_pressure = Column(Float, nullable=True)
    wind_speed = Column(Float, nullable=True)
    wind_deg = Column(Float, nullable=True)
    wind_u = Column(Float, nullable=True)
    wind_v = Column(Float, nullable=True)
    precipitation = Column(Float, nullable=True)
    pbl_height = Column(Float, nullable=True)
    solar_radiation = Column(Float, nullable=True)
    cloud_cover = Column(Float, nullable=True)
    dew_point = Column(Float, nullable=True)
    visibility = Column(Float, nullable=True)
    upwind_fire_intensity = Column(Float, default=0.0)
    upwind_fire_count = Column(Integer, default=0)
    stagnation = Column(Float, default=0.0)
    
    station = relationship("Station", back_populates="readings")

class StationBulletin(Base):
    """Latest CPCB national bulletin per station: 24 h means in ug/m3."""
    __tablename__ = "station_bulletins"
    station_id = Column(String, ForeignKey("stations.id"), primary_key=True)
    timestamp = Column(DateTime)                 # naive UTC
    pm25 = Column(Float, nullable=True)
    no2 = Column(Float, nullable=True)

class ForecastLog(Base):
    """Forecasts as issued, kept so live accuracy can be measured."""
    __tablename__ = "forecast_log"
    station_id = Column(String, ForeignKey("stations.id"), primary_key=True)
    issued = Column(DateTime, primary_key=True, index=True)      # naive UTC
    horizon = Column(Integer, primary_key=True)
    pm25 = Column(Float)
    pm25_lower = Column(Float)
    pm25_upper = Column(Float)
    no2 = Column(Float)
    reference = Column(Float, nullable=True)                     # 24 h mean at issue time

def init_db():
    Base.metadata.create_all(bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
