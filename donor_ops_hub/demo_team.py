"""Project-team display names for synthetic staff accounts, not donor records."""

# Stable internal IDs preserve existing assignments and activity ownership.
TEAM_ACCOUNTS = (
    ('manager', 'Bogdan Shalimov', 'manager'),
    ('avery', 'Chance Hansen', 'fundraiser'),
    ('jordan', 'Anna Reimers', 'fundraiser'),
    ('matthew', 'Matthew Lebrecht', 'fundraiser'),
)
SUPPORT_ACCOUNTS = (
    ('admin', 'Demo Administrator', 'administrator'),
    ('analyst', 'Demo Analyst', 'analyst'),
)
LOGIN_ALIASES = {'bogdan': 'manager', 'chance': 'avery', 'anna': 'jordan'}
FUNDRAISER_IDS = tuple(uid for uid, _, role in TEAM_ACCOUNTS if role == 'fundraiser')


def sync_staff(db, actor='demo-team-update'):
    """Apply requested display names without resetting passwords or assignments."""
    import store
    if store.settings(db).get('data_mode') != 'synthetic':
        raise ValueError('Project-team demo accounts require a synthetic workspace.')
    changes = []
    for uid, name, role in (*SUPPORT_ACCOUNTS, *TEAM_ACCOUNTS):
        existing = db.execute('SELECT name FROM users WHERE id=?', (uid,)).fetchone()
        if existing is None:
            db.execute('INSERT INTO users VALUES (?,?,?,?)',
                       (uid, name, role, store.password_hash('Demo-Only-2026!')))
            changes.append({'id': uid, 'name': name, 'created': True})
        elif existing['name'] != name:
            db.execute('UPDATE users SET name=? WHERE id=?', (name, uid))
            changes.append({'id': uid, 'before': existing['name'], 'name': name})
    if changes:
        store.audit(db, actor, 'demo_staff_names_updated', detail={'accounts': changes})
    return changes
