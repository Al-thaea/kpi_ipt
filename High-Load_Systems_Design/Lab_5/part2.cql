CREATE KEYSPACE IF NOT EXISTS ks_rf1 WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1};
CREATE KEYSPACE IF NOT EXISTS ks_rf2 WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 2};
CREATE KEYSPACE IF NOT EXISTS ks_rf3 WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 3};

CREATE TABLE IF NOT EXISTS ks_rf1.data (id int PRIMARY KEY, value text);
CREATE TABLE IF NOT EXISTS ks_rf2.data (id int PRIMARY KEY, value text);
CREATE TABLE IF NOT EXISTS ks_rf3.data (id int PRIMARY KEY, value text);
