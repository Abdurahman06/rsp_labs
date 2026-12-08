-- ЛР9: ролевая модель user/admin вместо GUEST/MANAGER из ЛР5.
BEGIN;
ALTER TABLE users DROP CONSTRAINT users_role_check;
UPDATE users SET role = CASE role WHEN 'MANAGER' THEN 'admin' ELSE 'user' END;
ALTER TABLE users ALTER COLUMN role SET DEFAULT 'user';
ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role IN ('user', 'admin'));
COMMIT;
