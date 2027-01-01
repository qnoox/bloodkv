"""How fast questions are, against DuckDB: python3 sqlspeed.py path/to/desk [scale=0.1] [threads,threads...] [-k PATTERN]

Two sets of tables are made with the same SQL in both: eight that look like those of TPC-H, and one wide table of page views.
Every question runs three times, and the best time counts.
"""
import os
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sqlkit

WORDS = "['furiously','quickly','special','requests','pending','deposits','ironic','accounts','final','packages','blithely','express','regular','theodolites','customer','complaints']"


def pick(i, salt, n):
    """A number below n that looks random and is the same everywhere."""
    return f"((({i}) * 48271 + {salt} * 40503) % 2147483647 * 69621 % 2147483629 % ({n}))"


def one_of(i, salt, words):
    return f"[{','.join(repr(w) for w in words)}][1 + {pick(i, salt, len(words))}]"


def make(scale):
    s, p, c, o = int(10000 * scale), int(200000 * scale), int(150000 * scale), int(1500000 * scale)
    text = lambda i, salt: " || ' ' || ".join(f"{WORDS}[1 + {pick(i, salt * 3 + k, 16)}]" for k in range(3))
    money = lambda i, salt, lo, hi: f"((({lo} + {pick(i, salt, (hi - lo) * 100)} / 100.0))::DECIMAL(15,2))"
    row = "l.ok * 8 + l.ln"
    ship = f"(DATE '1992-01-01' + ({pick('l.ok', 21, 2405)} + 1 + {pick(row, 25, 121)})::INTEGER)"
    return f"""
create table region as select i::INTEGER r_regionkey, ['AFRICA','AMERICA','ASIA','EUROPE','MIDDLE EAST'][i + 1] r_name from range(5) t(i);
create table nation as select i::INTEGER n_nationkey, ['ALGERIA','ARGENTINA','BRAZIL','CANADA','EGYPT','ETHIOPIA','FRANCE','GERMANY','INDIA','INDONESIA','IRAN','IRAQ','JAPAN','JORDAN','KENYA','MOROCCO','MOZAMBIQUE','PERU','CHINA','ROMANIA','SAUDI ARABIA','VIETNAM','RUSSIA','UNITED KINGDOM','UNITED STATES'][i + 1] n_name, [0,1,1,1,4,0,3,3,2,2,4,4,2,4,0,0,0,1,2,3,4,2,3,3,1][i + 1]::INTEGER n_regionkey from range(25) t(i);
create table supplier as select (i + 1)::BIGINT s_suppkey, 'Supplier#' || lpad((i + 1)::VARCHAR, 9, '0') s_name, {text('i', 1)} s_address, {pick('i', 4, 25)}::INTEGER s_nationkey, '25-' || {pick('i', 5, 9999999)} s_phone, {money('i', 6, -999, 9999)} s_acctbal, {text('i', 7)} s_comment from range({s}) t(i);
create table part as select (i + 1)::BIGINT p_partkey, {one_of('i', 1, 'almond antique aquamarine azure beige bisque black blanched blue forest green lavender'.split())} || ' ' || {one_of('i', 2, 'green red burlywood chiffon coral cream cyan dark deep dim'.split())} p_name, 'Manufacturer#' || (1 + {pick('i', 3, 5)}) p_mfgr, 'Brand#' || (1 + {pick('i', 3, 5)}) || (1 + {pick('i', 4, 5)}) p_brand, {one_of('i', 5, 'STANDARD SMALL MEDIUM LARGE ECONOMY PROMO'.split())} || ' ' || {one_of('i', 6, 'ANODIZED BURNISHED PLATED POLISHED BRUSHED'.split())} || ' ' || {one_of('i', 7, 'TIN NICKEL BRASS STEEL COPPER'.split())} p_type, (1 + {pick('i', 8, 50)})::INTEGER p_size, {one_of('i', 9, 'SM LG MED JUMBO WRAP'.split())} || ' ' || {one_of('i', 10, 'CASE BOX BAG JAR PKG PACK CAN DRUM'.split())} p_container, (900 + (i + 1) % 1000 + (i % 100) / 100.0)::DECIMAL(15,2) p_retailprice, {text('i', 11)} p_comment from range({p}) t(i);
create table partsupp as select (i // 4 + 1)::BIGINT ps_partkey, ((i // 4 + (i % 4) * ({s} // 4 + 1)) % {s} + 1)::BIGINT ps_suppkey, (1 + {pick('i', 1, 9999)})::BIGINT ps_availqty, {money('i', 2, 1, 1000)} ps_supplycost, {text('i', 3)} ps_comment from range({4 * p}) t(i);
create table customer as select (i + 1)::BIGINT c_custkey, 'Customer#' || lpad((i + 1)::VARCHAR, 9, '0') c_name, {text('i', 1)} c_address, {pick('i', 4, 25)}::INTEGER c_nationkey, (10 + {pick('i', 5, 25)}) || '-' || {pick('i', 6, 9999999)} c_phone, {money('i', 7, -999, 9999)} c_acctbal, {one_of('i', 8, 'AUTOMOBILE BUILDING FURNITURE MACHINERY HOUSEHOLD'.split())} c_mktsegment, {text('i', 9)} c_comment from range({c}) t(i);
create table orders as select (i + 1)::BIGINT o_orderkey, (1 + {pick('i', 20, max(c * 2 // 3, 1))})::BIGINT o_custkey, ['F','O','P'][1 + {pick('i', 22, 3)}] o_orderstatus, {money('i', 23, 900, 400000)} o_totalprice, DATE '1992-01-01' + {pick('i', 21, 2405)}::INTEGER o_orderdate, {one_of('i', 24, ['1-URGENT', '2-HIGH', '3-MEDIUM', '4-NOT SPECIFIED', '5-LOW'])} o_orderpriority, 'Clerk#' || lpad({pick('i', 26, max(o // 1500, 1))}::VARCHAR, 9, '0') o_clerk, 0::INTEGER o_shippriority, {text('i', 27)} o_comment from range({o}) t(i);
create table lineitem as select (l.ok + 1)::BIGINT l_orderkey, l.pk + 1 l_partkey, ((l.pk + {pick(row, 35, 4)} * ({s} // 4 + 1)) % {s} + 1)::BIGINT l_suppkey, (l.ln + 1)::BIGINT l_linenumber, (1 + {pick(row, 31, 50)})::DECIMAL(15,2) l_quantity, {money(row, 32, 900, 100000)} l_extendedprice, ({pick(row, 33, 11)} / 100.0)::DECIMAL(15,2) l_discount, ({pick(row, 34, 9)} / 100.0)::DECIMAL(15,2) l_tax, case when {ship} > DATE '1995-06-17' then 'N' when {pick(row, 36, 2)} = 0 then 'R' else 'A' end l_returnflag, case when {ship} > DATE '1995-06-17' then 'O' else 'F' end l_linestatus, {ship} l_shipdate, (DATE '1992-01-01' + ({pick('l.ok', 21, 2405)} + 30 + {pick(row, 37, 61)})::INTEGER) l_commitdate, {ship} + (1 + {pick(row, 38, 30)})::INTEGER l_receiptdate, {one_of(row, 39, ['DELIVER IN PERSON', 'COLLECT COD', 'NONE', 'TAKE BACK RETURN'])} l_shipinstruct, {one_of(row, 40, ['REG AIR', 'AIR', 'RAIL', 'SHIP', 'TRUCK', 'MAIL', 'FOB'])} l_shipmode, {text(row, 41)} l_comment from (select i // 4 ok, i % 4 ln, {pick('i', 30, p)} pk from range({4 * o}) t(i)) l;
create table hits as select i::BIGINT watch, (1 + {pick('i', 1, 100)} * {pick('i', 2, 60)})::INTEGER counter, DATE '2013-07-01' + {pick('i', 3, 31)}::INTEGER day_, TIMESTAMP '2013-07-01' + to_seconds({pick('i', 4, 2678400)}) at_, ({pick('i', 5, int(max(1700000 * scale, 10)))} * 7919)::BIGINT person, {pick('i', 6, 5000)}::INTEGER region, case when {pick('i', 7, 10)} < 9 then '' else {WORDS}[1 + {pick('i', 8, 16)}] || ' ' || {pick('i', 9, int(max(60000 * scale, 10)))} end phrase, case when {pick('i', 10, 5)} < 3 then '' else 'http://' || {one_of('i', 11, ['google.com', 'example.org', 'news.site', 'shop.net', 'forum.io'])} || '/' || {pick('i', 12, 20000)} end referer, 'http://' || {one_of('i', 13, ['a.example', 'b.example', 'c.google.example', 'd.example'])} || '/page/' || {pick('i', 14, int(max(300000 * scale, 10)))} url, {WORDS}[1 + {pick('i', 15, 16)}] || ' page ' || {pick('i', 14, 3000)} title, [1366, 1920, 1280, 1024, 768, 0][1 + {pick('i', 16, 6)}]::SMALLINT width, {pick('i', 17, 100)}::SMALLINT engine, (case when {pick('i', 18, 20)} = 0 then {pick('i', 19, 30)} else 0 end)::SMALLINT adv, {pick('i', 20, 2)}::SMALLINT refresh, ({pick('i', 21, 1000003)} * 1009)::INTEGER ip from range({int(10000000 * scale)}) t(i);
"""


TPC = {
    "h01": "select l_returnflag, l_linestatus, sum(l_quantity), sum(l_extendedprice), sum(l_extendedprice * (1 - l_discount)), sum(l_extendedprice * (1 - l_discount) * (1 + l_tax)), avg(l_quantity), avg(l_extendedprice), avg(l_discount), count(*) from lineitem where l_shipdate <= date '1998-09-02' group by 1, 2 order by 1, 2",
    "h02": "select s_acctbal, s_name, n_name, p_partkey, p_mfgr, s_address, s_phone, s_comment from part, supplier, partsupp, nation, region where p_partkey = ps_partkey and s_suppkey = ps_suppkey and p_size = 15 and p_type like '%BRASS' and s_nationkey = n_nationkey and n_regionkey = r_regionkey and r_name = 'EUROPE' and ps_supplycost = (select min(ps_supplycost) from partsupp, supplier, nation, region where p_partkey = ps_partkey and s_suppkey = ps_suppkey and s_nationkey = n_nationkey and n_regionkey = r_regionkey and r_name = 'EUROPE') order by s_acctbal desc, n_name, s_name, p_partkey limit 100",
    "h03": "select l_orderkey, sum(l_extendedprice * (1 - l_discount)) revenue, o_orderdate, o_shippriority from customer, orders, lineitem where c_mktsegment = 'BUILDING' and c_custkey = o_custkey and l_orderkey = o_orderkey and o_orderdate < date '1995-03-15' and l_shipdate > date '1995-03-15' group by l_orderkey, o_orderdate, o_shippriority order by revenue desc, o_orderdate, l_orderkey limit 10",
    "h04": "select o_orderpriority, count(*) from orders where o_orderdate >= date '1993-07-01' and o_orderdate < date '1993-10-01' and exists (select * from lineitem where l_orderkey = o_orderkey and l_commitdate < l_receiptdate) group by 1 order by 1",
    "h05": "select n_name, sum(l_extendedprice * (1 - l_discount)) revenue from customer, orders, lineitem, supplier, nation, region where c_custkey = o_custkey and l_orderkey = o_orderkey and l_suppkey = s_suppkey and c_nationkey = s_nationkey and s_nationkey = n_nationkey and n_regionkey = r_regionkey and r_name = 'ASIA' and o_orderdate >= date '1994-01-01' and o_orderdate < date '1995-01-01' group by n_name order by revenue desc",
    "h06": "select sum(l_extendedprice * l_discount) from lineitem where l_shipdate >= date '1994-01-01' and l_shipdate < date '1995-01-01' and l_discount between 0.05 and 0.07 and l_quantity < 24",
    "h07": "select supp_nation, cust_nation, l_year, sum(volume) from (select n1.n_name supp_nation, n2.n_name cust_nation, extract(year from l_shipdate) l_year, l_extendedprice * (1 - l_discount) volume from supplier, lineitem, orders, customer, nation n1, nation n2 where s_suppkey = l_suppkey and o_orderkey = l_orderkey and c_custkey = o_custkey and s_nationkey = n1.n_nationkey and c_nationkey = n2.n_nationkey and ((n1.n_name = 'FRANCE' and n2.n_name = 'GERMANY') or (n1.n_name = 'GERMANY' and n2.n_name = 'FRANCE')) and l_shipdate between date '1995-01-01' and date '1996-12-31') s group by all order by all",
    "h08": "select o_year, sum(case when nation = 'BRAZIL' then volume else 0 end) / sum(volume) from (select extract(year from o_orderdate) o_year, l_extendedprice * (1 - l_discount) volume, n2.n_name nation from part, supplier, lineitem, orders, customer, nation n1, nation n2, region where p_partkey = l_partkey and s_suppkey = l_suppkey and l_orderkey = o_orderkey and o_custkey = c_custkey and c_nationkey = n1.n_nationkey and n1.n_regionkey = r_regionkey and r_name = 'AMERICA' and s_nationkey = n2.n_nationkey and o_orderdate between date '1995-01-01' and date '1996-12-31' and p_type = 'ECONOMY ANODIZED STEEL') a group by o_year order by o_year",
    "h09": "select nation, o_year, sum(amount) from (select n_name nation, extract(year from o_orderdate) o_year, l_extendedprice * (1 - l_discount) - ps_supplycost * l_quantity amount from part, supplier, lineitem, partsupp, orders, nation where s_suppkey = l_suppkey and ps_suppkey = l_suppkey and ps_partkey = l_partkey and p_partkey = l_partkey and o_orderkey = l_orderkey and s_nationkey = n_nationkey and p_name like '%green%') p group by nation, o_year order by nation, o_year desc",
    "h10": "select c_custkey, c_name, sum(l_extendedprice * (1 - l_discount)) revenue, c_acctbal, n_name, c_address, c_phone, c_comment from customer, orders, lineitem, nation where c_custkey = o_custkey and l_orderkey = o_orderkey and o_orderdate >= date '1993-10-01' and o_orderdate < date '1994-01-01' and l_returnflag = 'R' and c_nationkey = n_nationkey group by c_custkey, c_name, c_acctbal, c_phone, n_name, c_address, c_comment order by revenue desc, c_custkey limit 20",
    "h11": "select ps_partkey, sum(ps_supplycost * ps_availqty) v from partsupp, supplier, nation where ps_suppkey = s_suppkey and s_nationkey = n_nationkey and n_name = 'GERMANY' group by ps_partkey having sum(ps_supplycost * ps_availqty) > (select sum(ps_supplycost * ps_availqty) * 0.0001 from partsupp, supplier, nation where ps_suppkey = s_suppkey and s_nationkey = n_nationkey and n_name = 'GERMANY') order by v desc, ps_partkey",
    "h12": "select l_shipmode, sum(case when o_orderpriority = '1-URGENT' or o_orderpriority = '2-HIGH' then 1 else 0 end), sum(case when o_orderpriority <> '1-URGENT' and o_orderpriority <> '2-HIGH' then 1 else 0 end) from orders, lineitem where o_orderkey = l_orderkey and l_shipmode in ('MAIL', 'SHIP') and l_commitdate < l_receiptdate and l_shipdate < l_commitdate and l_receiptdate >= date '1994-01-01' and l_receiptdate < date '1995-01-01' group by l_shipmode order by l_shipmode",
    "h13": "select c_count, count(*) custdist from (select c_custkey, count(o_orderkey) c_count from customer left outer join orders on c_custkey = o_custkey and o_comment not like '%special%requests%' group by c_custkey) c group by c_count order by custdist desc, c_count desc",
    "h14": "select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end) / sum(l_extendedprice * (1 - l_discount)) from lineitem, part where l_partkey = p_partkey and l_shipdate >= date '1995-09-01' and l_shipdate < date '1995-10-01'",
    "h15": "with revenue as (select l_suppkey supplier_no, sum(l_extendedprice * (1 - l_discount)) total_revenue from lineitem where l_shipdate >= date '1996-01-01' and l_shipdate < date '1996-04-01' group by l_suppkey) select s_suppkey, s_name, s_address, s_phone, total_revenue from supplier, revenue where s_suppkey = supplier_no and total_revenue = (select max(total_revenue) from revenue) order by s_suppkey",
    "h16": "select p_brand, p_type, p_size, count(distinct ps_suppkey) supplier_cnt from partsupp, part where p_partkey = ps_partkey and p_brand <> 'Brand#45' and p_type not like 'MEDIUM POLISHED%' and p_size in (49, 14, 23, 45, 19, 3, 36, 9) and ps_suppkey not in (select s_suppkey from supplier where s_comment like '%customer%complaints%') group by p_brand, p_type, p_size order by supplier_cnt desc, p_brand, p_type, p_size",
    "h17": "select sum(l_extendedprice) / 7.0 from lineitem, part where p_partkey = l_partkey and p_brand = 'Brand#23' and p_container = 'MED BOX' and l_quantity < (select 0.2 * avg(l_quantity) from lineitem where l_partkey = p_partkey)",
    "h18": "select c_name, c_custkey, o_orderkey, o_orderdate, o_totalprice, sum(l_quantity) from customer, orders, lineitem where o_orderkey in (select l_orderkey from lineitem group by l_orderkey having sum(l_quantity) > 180) and c_custkey = o_custkey and o_orderkey = l_orderkey group by c_name, c_custkey, o_orderkey, o_orderdate, o_totalprice order by o_totalprice desc, o_orderdate, o_orderkey limit 100",
    "h19": "select sum(l_extendedprice * (1 - l_discount)) from lineitem, part where (p_partkey = l_partkey and p_brand = 'Brand#12' and p_container in ('SM CASE', 'SM BOX', 'SM PACK', 'SM PKG') and l_quantity >= 1 and l_quantity <= 11 and p_size between 1 and 5 and l_shipmode in ('AIR', 'AIR REG') and l_shipinstruct = 'DELIVER IN PERSON') or (p_partkey = l_partkey and p_brand = 'Brand#23' and p_container in ('MED BAG', 'MED BOX', 'MED PKG', 'MED PACK') and l_quantity >= 10 and l_quantity <= 20 and p_size between 1 and 10 and l_shipmode in ('AIR', 'AIR REG') and l_shipinstruct = 'DELIVER IN PERSON') or (p_partkey = l_partkey and p_brand = 'Brand#34' and p_container in ('LG CASE', 'LG BOX', 'LG PACK', 'LG PKG') and l_quantity >= 20 and l_quantity <= 30 and p_size between 1 and 15 and l_shipmode in ('AIR', 'AIR REG') and l_shipinstruct = 'DELIVER IN PERSON')",
    "h20": "select s_name, s_address from supplier, nation where s_suppkey in (select ps_suppkey from partsupp where ps_partkey in (select p_partkey from part where p_name like 'forest%') and ps_availqty > (select 0.5 * sum(l_quantity) from lineitem where l_partkey = ps_partkey and l_suppkey = ps_suppkey and l_shipdate >= date '1994-01-01' and l_shipdate < date '1995-01-01')) and s_nationkey = n_nationkey and n_name = 'CANADA' order by s_name",
    "h21": "select s_name, count(*) numwait from supplier, lineitem l1, orders, nation where s_suppkey = l1.l_suppkey and o_orderkey = l1.l_orderkey and o_orderstatus = 'F' and l1.l_receiptdate > l1.l_commitdate and exists (select * from lineitem l2 where l2.l_orderkey = l1.l_orderkey and l2.l_suppkey <> l1.l_suppkey) and not exists (select * from lineitem l3 where l3.l_orderkey = l1.l_orderkey and l3.l_suppkey <> l1.l_suppkey and l3.l_receiptdate > l3.l_commitdate) and s_nationkey = n_nationkey and n_name = 'SAUDI ARABIA' group by s_name order by numwait desc, s_name limit 100",
    "h22": "select cntrycode, count(*), sum(c_acctbal) from (select substring(c_phone from 1 for 2) cntrycode, c_acctbal from customer where substring(c_phone from 1 for 2) in ('13', '31', '23', '29', '30', '18', '17') and c_acctbal > (select avg(c_acctbal) from customer where c_acctbal > 0.00 and substring(c_phone from 1 for 2) in ('13', '31', '23', '29', '30', '18', '17')) and not exists (select * from orders where o_custkey = c_custkey)) c group by cntrycode order by cntrycode",
}
VIEWS = {
    "v01": "select count(*) from hits",
    "v02": "select count(*) from hits where adv <> 0",
    "v03": "select sum(adv), count(*), avg(width) from hits",
    "v04": "select avg(person) from hits",
    "v05": "select count(distinct person) from hits",
    "v06": "select count(distinct phrase) from hits",
    "v07": "select min(day_), max(day_) from hits",
    "v08": "select adv, count(*) from hits where adv <> 0 group by adv order by count(*) desc, adv",
    "v09": "select region, count(distinct person) u from hits group by region order by u desc, region limit 10",
    "v10": "select region, sum(adv), count(*) c, avg(width), count(distinct person) from hits group by region order by c desc, region limit 10",
    "v13": "select phrase, count(*) c from hits where phrase <> '' group by phrase order by c desc, phrase limit 10",
    "v14": "select phrase, count(distinct person) u from hits where phrase <> '' group by phrase order by u desc, phrase limit 10",
    "v15": "select engine, phrase, count(*) c from hits where phrase <> '' group by engine, phrase order by c desc, engine, phrase limit 10",
    "v16": "select person, count(*) from hits group by person order by count(*) desc, person limit 10",
    "v17": "select person, phrase, count(*) from hits group by person, phrase order by count(*) desc, person, phrase limit 10",
    "v19": "select person, extract(minute from at_) m, phrase, count(*) from hits group by person, m, phrase order by count(*) desc, person, m, phrase limit 10",
    "v20": "select person from hits where person = 7919 * 435",
    "v21": "select count(*) from hits where url like '%google%'",
    "v22": "select phrase, min(url), count(*) c from hits where url like '%google%' and phrase <> '' group by phrase order by c desc, phrase limit 10",
    "v23": "select phrase, min(url), min(title), count(*) c, count(distinct person) from hits where title like '%final%' and url not like '%.google.%' and phrase <> '' group by phrase order by c desc, phrase limit 10",
    "v24": "select * from hits where url like '%google%' order by at_, watch limit 10",
    "v26": "select phrase from hits where phrase <> '' order by phrase limit 10",
    "v28": "select counter, avg(strlen(url)) l, count(*) c from hits where url <> '' group by counter having count(*) > 100 order by l desc, counter limit 25",
    "v29": "select regexp_replace(referer, '^https?://(?:www\\.)?([^/]+)/.*$', '\\1') k, avg(strlen(referer)) l, count(*) c, min(referer) from hits where referer <> '' group by k having count(*) > 100 order by l desc, k limit 25",
    "v30": "select " + ", ".join(f"sum(width + {i})" for i in range(30)) + " from hits",
    "v31": "select engine, ip, count(*) c, sum(refresh), avg(width) from hits where phrase <> '' group by engine, ip order by c desc, engine, ip limit 10",
    "v33": "select watch, ip, count(*) c, sum(refresh), avg(width) from hits group by watch, ip order by c desc, watch, ip limit 10",
    "v34": "select url, count(*) c from hits group by url order by c desc, url limit 10",
    "v36": "select ip, ip - 1, ip - 2, ip - 3, count(*) c from hits group by ip, ip - 1, ip - 2, ip - 3 order by c desc, ip limit 10",
    "v37": "select url, count(*) c from hits where counter = 62 and day_ >= '2013-07-01' and day_ <= '2013-07-31' and refresh = 0 and url <> '' group by url order by c desc, url limit 10",
    "v43": "select date_trunc('minute', at_) m, count(*) c from hits where counter = 62 and day_ >= '2013-07-14' and day_ <= '2013-07-15' and refresh = 0 group by m order by m limit 10 offset 100",
    "w01": "select region, watch, row_number() over (partition by region order by at_, watch) r from hits qualify r <= 2 order by region, r limit 10",
    "w02": "select sum(s) from (select sum(width) over (partition by engine order by watch rows between 100 preceding and current row) s from hits)",
    "s01": "select watch from hits order by title, url, watch offset 1000 limit 10",
}


def main():
    args, only = sys.argv[1:], ""
    if "-k" in args:
        i = args.index("-k")
        only = args[i + 1]
        del args[i:i + 2]
    desk, scale = args[0], float(args[1]) if len(args) > 1 else 0.1
    threads = [int(x) for x in (args[2] if len(args) > 2 else "1,4").split(",")]
    asks = {k: v for k, v in {**TPC, **VIEWS}.items() if re.search(only or ".", k)}
    tables = make(scale).strip().rstrip(";").split(";\n")
    texts = [t for n in threads for t in [f"set threads={n}"] + [x for x in asks.values() for _ in range(3)]]
    with tempfile.TemporaryFile() as f:
        f.write("\n;;\n".join(["set memory_limit='10GB'; set threads=4"] + tables + texts).encode())
        f.seek(0)
        p = subprocess.run([desk, "sql", "time"], stdin=f, stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=sqlkit.lean)
    parts = p.stdout.decode("utf-8", "replace").split("\n;;\n")[1:]
    if len(parts) < len(tables) + len(texts):
        print("FAIL the program ended:", p.returncode, p.stderr.decode("utf-8", "replace")[:300])
    mine = [(int(m.group(1)) / 1000 if (m := re.search(r"^~ (\d+)$", x, re.M)) else None, x) for x in parts]
    for t, (ms, x) in zip(tables, mine):
        if "\n!" in "\n" + x:
            print("FAIL", t[:60], x[:300])
    print("tables made in", round(sum(m[0] or 0 for m in mine[:len(tables)])), "ms")
    try:
        import duckdb
        con = duckdb.connect()
    except ImportError:
        con = None
    if con:
        con.execute("set memory_limit='10GB'; set threads=4")
        at = time.time()
        for t in tables:
            con.execute(t)
        print("tables made by DuckDB in", round((time.time() - at) * 1000), "ms")
    mine, i, table = mine[len(tables):], 0, {}
    for n in threads:
        i += 1
        if con:
            con.execute(f"set threads={n}")
        for k, q in asks.items():
            three = mine[i:i + 3]
            i += 3
            bad = [x for _, x in three if re.search(r"^! ", x, re.M)]
            us = min((ms for ms, _ in three if ms is not None), default=None)
            them, note = None, ("! " + bad[0][:100].replace("\n", " ")) if bad else ""
            if con:
                times = []
                for _ in range(3):
                    at = time.time()
                    con.execute(q).fetchall()
                    times.append((time.time() - at) * 1000)
                them = min(times)
                if n == threads[0] and three and not bad:
                    a = sqlkit.read(three[0][1] + "\n;;\n")
                    if len(a) != 1 or sqlkit.same(a[0], sqlkit.real(con, q)):
                        note = "ANOTHER ANSWER"
            table.setdefault(k, []).append((us, them, note))
    print("".ljust(5) + "".join(f"{f'{n} threads':>12}{'DuckDB':>9}{'times':>7}" for n in threads))
    for k, v in table.items():
        print(k.ljust(5) + "".join(f"{a or -1:12.1f}{b or -1:9.1f}{(a or 0) / b if b else 0:7.1f}" for a, b, _ in v), *[n for _, _, n in v if n])
    for j, n in enumerate(threads):
        r = sorted((v[j][0] or 0) / v[j][1] for v in table.values() if v[j][1])
        if r:
            print(f"{n} threads: {sum(x <= 1 for x in r)} of {len(r)} at least as fast as DuckDB, {sum(x <= 3 for x in r)} within 3 times, middle {r[len(r) // 2]:.1f}")


if __name__ == "__main__":
    main()
