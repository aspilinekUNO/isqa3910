-- Apply after migrate_conversations_bookmarks.sql; existing history is preserved.
IF OBJECT_ID(N'dbo.ChatHistory', N'U') IS NULL
    THROW 50000, 'Create ChatHistory using migrate_chat_history.sql first.', 1;
GO

IF COL_LENGTH(N'dbo.ChatHistory', N'OriginalQuestion') IS NULL
    ALTER TABLE [dbo].[ChatHistory] ADD [OriginalQuestion] NVARCHAR(MAX) NULL;
GO

IF COL_LENGTH(N'dbo.ChatHistory', N'BlockReason') IS NULL
    ALTER TABLE [dbo].[ChatHistory] ADD [BlockReason] NVARCHAR(100) NULL;
GO
