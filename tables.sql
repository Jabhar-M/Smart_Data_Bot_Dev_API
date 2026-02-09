---Data model for frontend application---

CREATE TABLE users (
    user_id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,  
    name VARCHAR(255),
    email VARCHAR(255),
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE sessions (
    session_id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,  
    user_id TEXT REFERENCES users(user_id), 
    start_time TIMESTAMP WITHOUT TIME ZONE,
    title VARCHAR(255), 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    is_active BOOLEAN DEFAULT TRUE
);

CREATE TABLE messages (
    message_id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,  
    session_id TEXT REFERENCES sessions(session_id), 
    timestamp TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    role VARCHAR(50),
    content TEXT,
    file_name TEXT,
    file_link TEXT,
    details TEXT
);

CREATE TABLE documents (
    documents_id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,  
    session_id TEXT, 
    message_id TEXT,
    file_id TEXT,
    file_name TEXT,
    file_type TEXT,
    content TEXT,
    embedding vector(3072),
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
);


CREATE TABLE feedback (
    feedback_id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,  
    user_id TEXT REFERENCES users(user_id), 
    session_id TEXT REFERENCES sessions(session_id), 
    feedback_text TEXT NOT NULL,
    thumb_up BOOLEAN,
    thumb_down BOOLEAN,
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    message_id TEXT REFERENCES messages(message_id)
);



