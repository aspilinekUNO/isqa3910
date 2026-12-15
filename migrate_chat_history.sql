-- Apply to an existing Azure SQL database without resetting its data.
IF OBJECT_ID(N'dbo.ChatHistory', N'U') IS NULL
BEGIN
    CREATE TABLE [dbo].[ChatHistory] (
        [ChatID] BIGINT IDENTITY(1,1) PRIMARY KEY,
        [UserIdentifier] NVARCHAR(255) COLLATE Latin1_General_100_BIN2 NOT NULL,
        [Question] NVARCHAR(MAX) NOT NULL,
        [Topic] NVARCHAR(MAX) NULL,
        [Blocked] BIT NOT NULL,
        [Results] NVARCHAR(MAX) NOT NULL,
        [CreatedAt] NVARCHAR(35) NOT NULL,
        INDEX idx_chat_history_user NONCLUSTERED ([UserIdentifier], [ChatID])
    );
END;

IF DATABASE_PRINCIPAL_ID(N'db_user_manager') IS NOT NULL
    GRANT SELECT, INSERT ON [dbo].[ChatHistory] TO db_user_manager;
