-- =====================================================
-- Azure SQL Database Schema: Information Tree + Users
-- =====================================================

SET ANSI_NULLS ON;
SET ANSI_PADDING ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET QUOTED_IDENTIFIER ON;
SET NUMERIC_ROUNDABORT OFF;
GO

-- ========== USERS TABLES ==========

CREATE TABLE [dbo].[Users] (
    [UserID] BIGINT PRIMARY KEY IDENTITY(1,1),
    [UserIdentifier] NVARCHAR(255) NOT NULL UNIQUE,
    [EntraObjectID] NVARCHAR(36) NULL,
    [DisplayName] NVARCHAR(255) NOT NULL,
    [Email] NVARCHAR(255) NULL,
    [Role] NVARCHAR(50) NOT NULL DEFAULT 'user', -- 'admin', 'staff', 'user'
    [School] NVARCHAR(255),
    [IsActive] BIT DEFAULT 1,
    [CreatedDate] DATETIME DEFAULT GETDATE(),
    [ModifiedDate] DATETIME DEFAULT GETDATE(),
    [LastLoginDate] DATETIME NULL,
    INDEX idx_user_identifier NONCLUSTERED ([UserIdentifier]),
    INDEX idx_email NONCLUSTERED ([Email]),
    INDEX idx_role NONCLUSTERED ([Role])
);

CREATE UNIQUE INDEX [ux_users_entra_object_id]
    ON [dbo].[Users] ([EntraObjectID]) WHERE [EntraObjectID] IS NOT NULL;

CREATE UNIQUE INDEX [ux_users_email]
    ON [dbo].[Users] ([Email]) WHERE [Email] IS NOT NULL;

CREATE TABLE [dbo].[UserIdentities] (
    [TenantID] NVARCHAR(36) NOT NULL,
    [ObjectID] NVARCHAR(36) NOT NULL,
    [UserIdentifier] NVARCHAR(255) NOT NULL UNIQUE,
    PRIMARY KEY ([TenantID], [ObjectID]),
    FOREIGN KEY ([UserIdentifier]) REFERENCES [dbo].[Users]([UserIdentifier])
);

CREATE TABLE [dbo].[UserSessions] (
    [SessionID] BIGINT PRIMARY KEY IDENTITY(1,1),
    [UserID] BIGINT NOT NULL,
    [SessionToken] NVARCHAR(500) NOT NULL,
    [CreatedDate] DATETIME DEFAULT GETDATE(),
    [ExpiryDate] DATETIME NOT NULL,
    [IsActive] BIT DEFAULT 1,
    FOREIGN KEY ([UserID]) REFERENCES [dbo].[Users]([UserID]),
    INDEX idx_user_session NONCLUSTERED ([UserID]),
    INDEX idx_token NONCLUSTERED ([SessionToken])
);

CREATE TABLE [dbo].[UserSearchHistory] (
    [SearchHistoryID] BIGINT PRIMARY KEY IDENTITY(1,1),
    [UserID] BIGINT NOT NULL,
    [SearchQuery] NVARCHAR(500) NOT NULL,
    [SearchTopic] NVARCHAR(500),
    [ResultCount] INT DEFAULT 0,
    [SearchDate] DATETIME DEFAULT GETDATE(),
    FOREIGN KEY ([UserID]) REFERENCES [dbo].[Users]([UserID]),
    INDEX idx_user_search NONCLUSTERED ([UserID], [SearchDate]),
    INDEX idx_search_query NONCLUSTERED ([SearchQuery])
);

CREATE TABLE [dbo].[UserPreferences] (
    [PreferenceID] BIGINT PRIMARY KEY IDENTITY(1,1),
    [UserID] BIGINT NOT NULL UNIQUE,
    [Theme] NVARCHAR(50) DEFAULT 'light', -- 'light', 'dark'
    [NotificationsEnabled] BIT DEFAULT 1,
    [SavedFilters] NVARCHAR(MAX), -- JSON
    [PreferredCategory] NVARCHAR(255),
    [ModifiedDate] DATETIME DEFAULT GETDATE(),
    FOREIGN KEY ([UserID]) REFERENCES [dbo].[Users]([UserID])
);

CREATE TABLE [dbo].[ChatHistory] (
    [ChatID] BIGINT IDENTITY(1,1) PRIMARY KEY,
    [UserIdentifier] NVARCHAR(255) COLLATE Latin1_General_100_BIN2 NOT NULL,
    [Question] NVARCHAR(MAX) NOT NULL,
    [Topic] NVARCHAR(MAX) NULL,
    [Blocked] BIT NOT NULL,
    [Results] NVARCHAR(MAX) NOT NULL,
    [CreatedAt] NVARCHAR(35) NOT NULL,
    [ConversationID] VARCHAR(36) NULL,
    [OriginalQuestion] NVARCHAR(MAX) NULL,
    [BlockReason] NVARCHAR(100) NULL,
    INDEX idx_chat_history_user NONCLUSTERED ([UserIdentifier], [ChatID])
);

CREATE TABLE [dbo].[Bookmarks] (
    [UserIdentifier] NVARCHAR(255) COLLATE Latin1_General_100_BIN2 NOT NULL,
    [ResourceID] NVARCHAR(120) COLLATE Latin1_General_100_BIN2 NOT NULL,
    [CreatedAt] NVARCHAR(35) NOT NULL,
    PRIMARY KEY ([UserIdentifier], [ResourceID])
);

CREATE TABLE [dbo].[feedback] (
    [id] BIGINT IDENTITY(1,1) PRIMARY KEY,
    [resource_id] NVARCHAR(120) NOT NULL,
    [resource_name] NVARCHAR(2000) NOT NULL,
    [rating] TINYINT NOT NULL CHECK ([rating] BETWEEN 1 AND 5),
    [comment] NVARCHAR(1500) NOT NULL DEFAULT '',
    [access_method] NVARCHAR(10) NOT NULL,
    [submitted_at] NVARCHAR(35) NOT NULL,
    [query] NVARCHAR(500) NOT NULL DEFAULT '',
    [topic] NVARCHAR(60) NOT NULL DEFAULT '',
    [user_identifier] NVARCHAR(255) NOT NULL,
    FOREIGN KEY ([user_identifier]) REFERENCES [dbo].[Users]([UserIdentifier]),
    INDEX idx_feedback_user NONCLUSTERED ([user_identifier], [id])
);

-- ========== INFORMATION TREE TABLES ==========

CREATE TABLE [dbo].[Categories] (
    [CategoryID] BIGINT IDENTITY(1,1) CONSTRAINT PK_Categories_CategoryID PRIMARY KEY,
    [ParentCategoryID] BIGINT NULL,
    [CategoryLabel] NVARCHAR(500) NOT NULL,
    [CategoryPath] NVARCHAR(500), -- Hierarchical path: '1/5/12'
    [Description] NVARCHAR(MAX),
    [SortOrder] INT DEFAULT 0,
    [CreatedDate] DATETIME DEFAULT GETDATE(),
    [ModifiedDate] DATETIME DEFAULT GETDATE(),
    [IsActive] BIT DEFAULT 1,
    FOREIGN KEY ([ParentCategoryID]) REFERENCES [dbo].[Categories]([CategoryID]),
    INDEX idx_parent NONCLUSTERED ([ParentCategoryID]),
    INDEX idx_path NONCLUSTERED ([CategoryPath]),
    INDEX idx_label NONCLUSTERED ([CategoryLabel])
);

CREATE TABLE [dbo].[Topics] (
    [TopicID] BIGINT IDENTITY(1,1) CONSTRAINT PK_Topics_TopicID PRIMARY KEY,
    [CategoryID] BIGINT NOT NULL,
    [TopicLabel] NVARCHAR(500) NOT NULL,
    [TopicPath] NVARCHAR(500), -- Hierarchical path
    [Coverage] NVARCHAR(50) NOT NULL DEFAULT 'needs_source_mapping', -- 'mapped', 'needs_source_mapping', 'partial'
    [Description] NVARCHAR(MAX),
    [SortOrder] INT DEFAULT 0,
    [CreatedDate] DATETIME DEFAULT GETDATE(),
    [ModifiedDate] DATETIME DEFAULT GETDATE(),
    [IsActive] BIT DEFAULT 1,
    FOREIGN KEY ([CategoryID]) REFERENCES [dbo].[Categories]([CategoryID]),
    INDEX idx_category NONCLUSTERED ([CategoryID]),
    INDEX idx_path NONCLUSTERED ([TopicPath]),
    INDEX idx_coverage NONCLUSTERED ([Coverage]),
    INDEX idx_label NONCLUSTERED ([TopicLabel])
);

CREATE TABLE [dbo].[Resources] (
    [ResourceID] BIGINT PRIMARY KEY IDENTITY(1,1),
    [TopicID] BIGINT NOT NULL,
    [ResourceExternalID] NVARCHAR(100) NOT NULL, -- e.g., 'STAFF-001', 'MPS-DIRECT-001'
    [ResourceName] NVARCHAR(500),
    [ResourceType] NVARCHAR(100), -- Resource classification
    [CreatedDate] DATETIME DEFAULT GETDATE(),
    [ModifiedDate] DATETIME DEFAULT GETDATE(),
    [IsActive] BIT DEFAULT 1,
    FOREIGN KEY ([TopicID]) REFERENCES [dbo].[Topics]([TopicID]),
    INDEX idx_topic NONCLUSTERED ([TopicID]),
    INDEX idx_external_id NONCLUSTERED ([ResourceExternalID]),
    INDEX idx_resource_type NONCLUSTERED ([ResourceType]),
    CONSTRAINT UQ_TopicResource UNIQUE ([TopicID], [ResourceExternalID]) -- Prevent duplicates within same topic
);

-- ========== USAGE & ANALYTICS TABLES ==========

CREATE TABLE [dbo].[SearchAnalytics] (
    [AnalyticsID] BIGINT PRIMARY KEY IDENTITY(1,1),
    [UserID] BIGINT,
    [SearchQuery] NVARCHAR(500) NOT NULL,
    [ResultCount] INT DEFAULT 0,
    [TimeSpentMs] INT DEFAULT 0,
    [ResultClicked] BIT DEFAULT 0,
    [ClickedResourceID] BIGINT,
    [SearchDate] DATETIME DEFAULT GETDATE(),
    FOREIGN KEY ([UserID]) REFERENCES [dbo].[Users]([UserID]),
    FOREIGN KEY ([ClickedResourceID]) REFERENCES [dbo].[Resources]([ResourceID]),
    INDEX idx_analytics_date NONCLUSTERED ([SearchDate]),
    INDEX idx_analytics_user NONCLUSTERED ([UserID])
);

CREATE TABLE [dbo].[TreeAuditLog] (
    [AuditID] BIGINT PRIMARY KEY IDENTITY(1,1),
    [UserID] BIGINT,
    [TableName] NVARCHAR(255),
    [RecordID] BIGINT,
    [Action] NVARCHAR(50), -- 'INSERT', 'UPDATE', 'DELETE'
    [OldValue] NVARCHAR(MAX),
    [NewValue] NVARCHAR(MAX),
    [ChangeDate] DATETIME DEFAULT GETDATE(),
    FOREIGN KEY ([UserID]) REFERENCES [dbo].[Users]([UserID]),
    INDEX idx_audit_date NONCLUSTERED ([ChangeDate]),
    INDEX idx_audit_table NONCLUSTERED ([TableName])
);

-- ========== FULL-TEXT SEARCH SETUP ==========

-- Create Full-Text Catalog
CREATE FULLTEXT CATALOG ftCatalog AS DEFAULT;

-- Create Full-Text Indexes for fast searching
CREATE FULLTEXT INDEX ON [dbo].[Categories] (CategoryLabel)
    KEY INDEX PK_Categories_CategoryID
    WITH (STOPLIST = SYSTEM);

CREATE FULLTEXT INDEX ON [dbo].[Topics] (TopicLabel)
    KEY INDEX PK_Topics_TopicID
    WITH (STOPLIST = SYSTEM);

GO

-- ========== VIEWS FOR COMMON QUERIES ==========

CREATE VIEW [dbo].[vwTopicsWithResources] AS
SELECT 
    c.CategoryID,
    c.CategoryLabel,
    c.CategoryPath,
    t.TopicID,
    t.TopicLabel,
    t.TopicPath,
    t.Coverage,
    COUNT(r.ResourceID) AS ResourceCount,
    STRING_AGG(r.ResourceExternalID, ', ') AS ResourceIDs
FROM [dbo].[Categories] c
INNER JOIN [dbo].[Topics] t ON c.CategoryID = t.CategoryID
LEFT JOIN [dbo].[Resources] r ON t.TopicID = r.TopicID
WHERE c.IsActive = 1 AND t.IsActive = 1
GROUP BY c.CategoryID, c.CategoryLabel, c.CategoryPath, 
         t.TopicID, t.TopicLabel, t.TopicPath, t.Coverage;

GO

CREATE VIEW [dbo].[vwCategoryHierarchy] AS
WITH PathCTE AS (
    SELECT 
        CategoryID,
        CategoryLabel,
        CAST(CategoryID AS NVARCHAR(MAX)) AS Path,
        0 AS Depth,
        ParentCategoryID
    FROM [dbo].[Categories]
    WHERE ParentCategoryID IS NULL AND IsActive = 1
    
    UNION ALL
    
    SELECT 
        c.CategoryID,
        c.CategoryLabel,
        p.Path + '/' + CAST(c.CategoryID AS NVARCHAR(MAX)),
        p.Depth + 1,
        c.ParentCategoryID
    FROM [dbo].[Categories] c
    INNER JOIN PathCTE p ON c.ParentCategoryID = p.CategoryID
    WHERE c.IsActive = 1
)
SELECT * FROM PathCTE;

GO

-- ========== STORED PROCEDURES FOR COMMON OPERATIONS ==========

CREATE PROCEDURE [dbo].[sp_SearchTopics]
    @SearchTerm NVARCHAR(1000)
AS
BEGIN
    SELECT TOP 50
        c.CategoryID,
        c.CategoryLabel,
        c.CategoryPath,
        t.TopicID,
        t.TopicLabel,
        t.TopicPath,
        t.Coverage,
        COUNT(r.ResourceID) AS ResourceCount
    FROM [dbo].[Topics] t
    INNER JOIN [dbo].[Categories] c ON t.CategoryID = c.CategoryID
    LEFT JOIN [dbo].[Resources] r ON t.TopicID = r.TopicID
    WHERE (t.TopicLabel LIKE '%' + @SearchTerm + '%'
        OR c.CategoryLabel LIKE '%' + @SearchTerm + '%'
        OR FREETEXT((t.TopicLabel), @SearchTerm))
        AND t.IsActive = 1
        AND c.IsActive = 1
    GROUP BY c.CategoryID, c.CategoryLabel, c.CategoryPath, 
             t.TopicID, t.TopicLabel, t.TopicPath, t.Coverage
    ORDER BY ResourceCount DESC, t.TopicLabel;
END;

GO

CREATE PROCEDURE [dbo].[sp_GetCategoryTree]
    @CategoryID BIGINT = NULL
AS
BEGIN
    WITH TreeCTE AS (
        SELECT 
            CategoryID,
            ParentCategoryID,
            CategoryLabel,
            CategoryPath,
            0 AS Level,
            CAST(CategoryLabel AS NVARCHAR(MAX)) AS FullPath
        FROM [dbo].[Categories]
        WHERE (@CategoryID IS NULL AND ParentCategoryID IS NULL 
            OR @CategoryID IS NOT NULL AND CategoryID = @CategoryID)
            AND IsActive = 1
        
        UNION ALL
        
        SELECT 
            c.CategoryID,
            c.ParentCategoryID,
            c.CategoryLabel,
            c.CategoryPath,
            t.Level + 1,
            t.FullPath + ' > ' + c.CategoryLabel
        FROM [dbo].[Categories] c
        INNER JOIN TreeCTE t ON c.ParentCategoryID = t.CategoryID
        WHERE c.IsActive = 1
    )
    SELECT * FROM TreeCTE ORDER BY Level, CategoryLabel;
END;

GO

CREATE PROCEDURE [dbo].[sp_LogSearch]
    @UserID BIGINT,
    @SearchQuery NVARCHAR(1000),
    @SearchTopic NVARCHAR(500) = NULL,
    @ResultCount INT = 0
AS
BEGIN
    INSERT INTO [dbo].[UserSearchHistory] 
        ([UserID], [SearchQuery], [SearchTopic], [ResultCount])
    VALUES (@UserID, @SearchQuery, @SearchTopic, @ResultCount);
    
    INSERT INTO [dbo].[SearchAnalytics]
        ([UserID], [SearchQuery], [ResultCount])
    VALUES (@UserID, @SearchQuery, @ResultCount);
END;

GO

-- ========== SECURITY ==========

-- Create a database role for read-only access (for search operations)
CREATE ROLE db_search_reader;
GRANT SELECT ON [dbo].[Categories] TO db_search_reader;
GRANT SELECT ON [dbo].[Topics] TO db_search_reader;
GRANT SELECT ON [dbo].[Resources] TO db_search_reader;
GRANT SELECT ON [dbo].[vwTopicsWithResources] TO db_search_reader;
GRANT SELECT ON [dbo].[vwCategoryHierarchy] TO db_search_reader;
GRANT EXECUTE ON [dbo].[sp_SearchTopics] TO db_search_reader;

-- Create a database role for user management
CREATE ROLE db_user_manager;
GRANT SELECT, INSERT, UPDATE ON [dbo].[Users] TO db_user_manager;
GRANT SELECT, INSERT ON [dbo].[UserIdentities] TO db_user_manager;
GRANT SELECT, INSERT, UPDATE ON [dbo].[UserSessions] TO db_user_manager;
GRANT SELECT, INSERT ON [dbo].[UserSearchHistory] TO db_user_manager;
GRANT SELECT, INSERT, UPDATE ON [dbo].[UserPreferences] TO db_user_manager;
GRANT SELECT, INSERT ON [dbo].[ChatHistory] TO db_user_manager;
GRANT SELECT, INSERT, DELETE ON [dbo].[Bookmarks] TO db_user_manager;
GRANT SELECT, INSERT ON [dbo].[feedback] TO db_user_manager;
GRANT EXECUTE ON [dbo].[sp_LogSearch] TO db_user_manager;
