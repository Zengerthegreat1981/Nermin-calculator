import pymysql

# Django talks to MySQL through PyMySQL (pure Python, nothing to compile).
pymysql.version_info = (2, 2, 1, "final", 0)
pymysql.install_as_MySQLdb()
