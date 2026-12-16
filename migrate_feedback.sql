-- Create user-linked feedback storage without changing existing data.
IF OBJECT_ID(N'dbo.Users', N'U') IS NULL
    THROW 50000, 'Create the Users table before applying this migration.', 1;
GO

IF OBJECT_ID(N'dbo.feedback', N'U') IS NULL
BEGIN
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
END;
GO

IF DATABASE_PRINCIPAL_ID(N'db_user_manager') IS NOT NULL
    GRANT SELECT, INSERT ON [dbo].[feedback] TO db_user_manager;
GO
