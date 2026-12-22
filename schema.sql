CREATE TABLE IF NOT EXISTS restaurants (
  id text PRIMARY KEY, name text, city text, cuisine text, description text,
  lat double precision, lng double precision, rating numeric,
  open_hours text, is_open boolean, price_band int
);
CREATE TABLE IF NOT EXISTS dishes (
  id text PRIMARY KEY, restaurant_id text REFERENCES restaurants(id),
  name text, veg_type text, jain_friendly boolean, spice_level int,
  allergens text[] NOT NULL DEFAULT '{}', price int, prep_minutes int, rating numeric
);
CREATE TABLE IF NOT EXISTS users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email text UNIQUE NOT NULL, password_hash text, name text, address text,
  city text, lat double precision, lng double precision,
  diet text NOT NULL, allergens text[] NOT NULL DEFAULT '{}', budget int DEFAULT 500
);
CREATE TABLE IF NOT EXISTS tokens (
  token_hash text PRIMARY KEY, user_id uuid REFERENCES users(id), created_at timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS cart_items (
  user_id uuid REFERENCES users(id), dish_id text REFERENCES dishes(id),
  qty int NOT NULL CHECK (qty > 0), PRIMARY KEY (user_id, dish_id)
);
CREATE TABLE IF NOT EXISTS confirmations (
  id text PRIMARY KEY, user_id uuid REFERENCES users(id), cart_hash text,
  total int, expires_at timestamptz, used boolean DEFAULT false
);
CREATE TABLE IF NOT EXISTS orders (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid REFERENCES users(id),
  restaurant_id text REFERENCES restaurants(id), total int, address text,
  prep_min int, eta_min int, placed_at timestamptz DEFAULT now(), cancelled_at timestamptz
);
CREATE TABLE IF NOT EXISTS order_items (
  order_id uuid REFERENCES orders(id), dish_id text, name text, price int, qty int
);