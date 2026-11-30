"""Database models for astronomical data."""

from datetime import datetime, timezone
from sqlalchemy import Column, Integer, Float, String, Text, Index, DateTime, func
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base ORM class for TaarYa relational tables."""


class Star(Base):
    """Star catalog entry from Gaia/SIMBAD."""

    __tablename__ = "stars"

    # Primary identifier
    id = Column(Integer, primary_key=True, autoincrement=True)
    source_id = Column(String(50), unique=True, index=True, nullable=False)

    # Coordinates (J2000)
    ra = Column(Float, nullable=False, doc="Right Ascension in degrees")
    dec = Column(Float, nullable=False, doc="Declination in degrees")

    # Astrometric parameters
    parallax = Column(Float, doc="Parallax in milliarcseconds")
    parallax_error = Column(Float, doc="Standard error of parallax")
    pmra = Column(Float, doc="Proper motion in RA (mas/yr)")
    pmra_error = Column(Float, doc="Standard error of proper motion in RA")
    pmdec = Column(Float, doc="Proper motion in Dec (mas/yr)")
    pmdec_error = Column(Float, doc="Standard error of proper motion in Dec")

    # Kinematics
    radial_velocity = Column(Float, doc="Radial velocity in km/s")
    radial_velocity_error = Column(Float, doc="Standard error of radial velocity")

    # Photometric data
    phot_g_mean_mag = Column(Float, doc="G-band mean magnitude")
    phot_bp_mean_mag = Column(Float, doc="BP-band mean magnitude")
    phot_rp_mean_mag = Column(Float, doc="RP-band mean magnitude")
    bp_rp = Column(Float, doc="BP-RP color index (phot_bp_mean_mag - phot_rp_mean_mag)")
    
    # Signal-to-Noise / Quality
    phot_g_mean_flux_over_error = Column(Float, doc="G-band flux SNR")
    astrometric_sigma5d_max = Column(Float, doc="Astrometric five-parameter semi-major axis")

    # Quality flags
    ruwe = Column(Float, doc="Renormalized unit weight error")

    # Catalog metadata
    catalog_source = Column(String(20), default="GAIA", doc="Source catalog")
    object_class = Column(String(40), nullable=True, doc="Optional astrophysical object class")
    
    # Transient fields
    is_transient = Column(Integer, default=0, doc="Flag for transient alerts (0=archival, 1=active)")
    alert_name = Column(String(100), nullable=True, doc="Name of the alert (e.g. Gaia24abc)")

    # Indexes for Q3C spatial queries
    __table_args__ = (
        Index("idx_q3c_stars", "ra", "dec"),  # Standard composite index
        Index("idx_q3c_ipix", func.q3c_ang2ipix(ra, dec)),  # Q3C spatial index
    )


class Paper(Base):
    """ArXiv paper metadata."""

    __tablename__ = "papers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    arxiv_id = Column(String(50), unique=True, index=True, nullable=False)
    title = Column(String(500), nullable=False)
    authors = Column(Text)
    abstract = Column(Text)
    categories = Column(String(200))
    published_date = Column(String(20))
    updated_date = Column(String(20))

    # For vector search reference
    qdrant_collection = Column(String(50), default="papers")
    qdrant_point_ids = Column(Text, doc="JSON array of Qdrant point IDs for chunks")


class ObservationMetadata(Base):
    """Additional observational metadata."""

    __tablename__ = "observations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    star_id = Column(Integer, index=True)
    observation_time = Column(String(50))
    telescope = Column(String(100))
    wavelength_band = Column(String(50))
    notes = Column(Text)


class Region(Base):
    """Ingested sky region with star count."""

    __tablename__ = "regions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), unique=True, nullable=False)
    ra = Column(Float, nullable=False)
    dec = Column(Float, nullable=False)
    radius_deg = Column(Float, nullable=False)
    star_count = Column(Integer, default=0)
    ingested_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
