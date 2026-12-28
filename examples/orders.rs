// Orders that several workers share, and none gets lost when a worker dies. No packages, not even a client: the protocol
// is thirty lines, so a language nobody wrote a client for is no problem either.
//
//   build/bloodkv &
//   rustc --edition 2021 -O -o build/orders examples/orders.rs && build/orders
use std::io::{BufRead, BufReader, Read, Result, Write};
use std::{env, net::TcpStream, thread, time::Duration};

#[derive(Debug, Clone)]
enum Reply { Nil, Int(i64), Text(String), List(Vec<Reply>), Error(String) }

struct Db { from: BufReader<TcpStream> }

impl Db {
    fn open() -> Result<Db> {
        let at = env::var("BLOODKV_ADDR").unwrap_or("127.0.0.1:6379".into());
        Ok(Db { from: BufReader::new(TcpStream::connect(at)?) })
    }

    /// A command is a list of strings, each with its length in front.
    fn ask(&mut self, words: &[&str]) -> Result<Reply> {
        let mut out = format!("*{}\r\n", words.len());
        for w in words { out += &format!("${}\r\n{}\r\n", w.len(), w); }
        self.from.get_mut().write_all(out.as_bytes())?;
        self.reply()
    }

    /// The first character of an answer says what it is.
    fn reply(&mut self) -> Result<Reply> {
        let mut line = String::new();
        self.from.read_line(&mut line)?;
        let (kind, rest) = line.trim_end().split_at(1);
        let n = rest.parse::<i64>().unwrap_or(0);
        Ok(match kind {
            "+" => Reply::Text(rest.into()),
            "-" => Reply::Error(rest.into()),
            ":" => Reply::Int(n),
            "$" | "*" if n < 0 => Reply::Nil,
            "$" => {
                let mut bytes = vec![0; n as usize + 2];
                self.from.read_exact(&mut bytes)?;
                Reply::Text(String::from_utf8_lossy(&bytes[..n as usize]).into())
            }
            _ => Reply::List((0..n).map(|_| self.reply()).collect::<Result<_>>()?),
        })
    }
}

impl Reply {
    fn list(&self) -> &[Reply] { if let Reply::List(v) = self { v } else { &[] } }
    fn text(&self) -> &str { if let Reply::Text(s) = self { s } else { "" } }
}

/// Takes orders until there are none left. The clumsy worker dies with its second one in its hands.
fn work(name: &str, clumsy: bool) -> Result<u32> {
    let (mut db, mut done) = (Db::open()?, 0);
    loop {
        // First what somebody else took more than half a second ago and never finished, then what is new.
        let left = db.ask(&["XAUTOCLAIM", "orders", "kitchen", name, "500", "0", "COUNT", "1"])?;
        let mut mine = left.list().get(1).map(|l| l.list().to_vec()).unwrap_or_default();
        let found = !mine.is_empty();
        if !found {
            let new = db.ask(&["XREADGROUP", "GROUP", "kitchen", name, "COUNT", "1", "BLOCK", "800", "STREAMS", "orders", ">"])?;
            mine = new.list().first().map(|s| s.list()[1].list().to_vec()).unwrap_or_default();
        }
        let Some(order) = mine.first() else {
            // Nothing new. But is somebody still at work, who might drop it?
            if let Some(Reply::Int(0)) = db.ask(&["XPENDING", "orders", "kitchen"])?.list().first() { return Ok(done) }
            continue;
        };
        let (id, dish) = (order.list()[0].text(), order.list()[1].list()[1].text());
        if clumsy && done == 1 { println!("{name:5} drops the {dish} and is gone"); return Ok(done); }
        thread::sleep(Duration::from_millis(120));
        db.ask(&["XACK", "orders", "kitchen", id])?;
        println!("{name:5} made the {dish}{}", if found { ", which somebody had left lying" } else { "" });
        done += 1;
    }
}

fn main() -> Result<()> {
    let mut db = Db::open()?;
    db.ask(&["DEL", "orders"])?;
    if let Reply::Error(e) = db.ask(&["XGROUP", "CREATE", "orders", "kitchen", "0", "MKSTREAM"])? { panic!("{e}") }
    let menu = ["soup", "pizza", "risotto", "salad", "burger", "curry", "pancakes", "ramen", "tacos"];
    for dish in menu { db.ask(&["XADD", "orders", "MAXLEN", "~", "1000", "*", "dish", dish])?; }
    let cooks = [("Ada", false), ("Bob", true), ("Cleo", false)].map(|(name, clumsy)| thread::spawn(move || work(name, clumsy)));
    let made: u32 = cooks.into_iter().map(|c| c.join().unwrap().unwrap()).sum();
    if let Reply::Int(n) = db.ask(&["XLEN", "orders"])? { println!("{n} orders, {made} made"); }
    Ok(())
}
