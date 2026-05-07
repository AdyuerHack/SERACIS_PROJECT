import xmlrpc.client
common = xmlrpc.client.ServerProxy('http://localhost:8069/xmlrpc/2/common')

creds = [
    ('admin', 'admin'),
    ('adyuerbetter@gmail.com', 'ADy-+@150304')
]

dbs = ['seracis_dev', 'seracis_test']

for db in dbs:
    for u, p in creds:
        try:
            uid = common.authenticate(db, u, p, {})
            print(f"DB: {db} | User: {u} | UID: {uid}")
        except Exception as e:
            print(f"DB: {db} | User: {u} | Error: {e}")
