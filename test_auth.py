import xmlrpc.client
common = xmlrpc.client.ServerProxy('http://localhost:8069/xmlrpc/2/common')
uid = common.authenticate('seracis_test', 'admin', 'admin', {})
print('UID for admin/admin:', uid)
uid2 = common.authenticate('seracis_test', 'adyuerbetter@gmail.com', 'ADy-+@150304', {})
print('UID for adyuerbetter:', uid2)
