-- Apply after migrate_chat_history.sql; existing history remains unchanged.
IF OBJECT_ID(N'dbo.ChatHistory', N'U') IS NULL
    THROW 50000, 'Create ChatHistory using migrate_chat_history.sql first.', 1;
GO

IF COL_LENGTH(N'dbo.ChatHistory', N'ConversationID') IS NULL
    ALTER TABLE [dbo].[ChatHistory] ADD [ConversationID] VARCHAR(36) NULL;
GO

IF OBJECT_ID(N'dbo.Bookmarks', N'U') IS NULL
BEGIN
    CREATE TABLE [dbo].[Bookmarks] (
        [UserIdentifier] NVARCHAR(255) COLLATE Latin1_General_100_BIN2 NOT NULL,
        [ResourceID] NVARCHAR(120) COLLATE Latin1_General_100_BIN2 NOT NULL,
        [CreatedAt] NVARCHAR(35) NOT NULL,
        PRIMARY KEY ([UserIdentifier], [ResourceID])
    );
END;
GO

IF DATABASE_PRINCIPAL_ID(N'db_user_manager') IS NOT NULL
BEGIN
    GRANT SELECT, INSERT ON [dbo].[ChatHistory] TO db_user_manager;
    GRANT SELECT, INSERT, DELETE ON [dbo].[Bookmarks] TO db_user_manager;
END;
GO
