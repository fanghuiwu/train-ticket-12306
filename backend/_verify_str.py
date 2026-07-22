from app.crawler.candidate_12306 import _build_passenger_info, _build_secret_list
ps = [{"passenger_type":"1","name":"张三","id_type_code":"1","id_number":"320...","allEncStr":"ENC"}]
info = _build_passenger_info(ps, "二等座")
assert info == "1#张三#1#320...#ENC#0,", info
info2 = _build_passenger_info(ps, "硬卧")
assert info2.endswith("#1,"), info2  # 卧铺下铺=1
sl = _build_secret_list("SECRET", "O")
assert sl == "SECRET#O|", sl
print("ok")
