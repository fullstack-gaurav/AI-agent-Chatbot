from config.config import DATABASE_URL
import psycopg
from psycopg.rows import dict_row

def db_connect():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)
