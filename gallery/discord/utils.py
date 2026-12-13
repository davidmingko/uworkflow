import discord

def find_channel_in_category(ctx, category_name: str, channel_name: str):
    guild = ctx.guild

    category = discord.utils.get(guild.categories, name=category_name)
    
    if not category:
        return None

    return discord.utils.get(category.channels, name=channel_name)

async def modify_channel_access(channel: discord.TextChannel, target_user: discord.Member, action: str):
    if action == "grant":
        await channel.set_permissions(
            target_user, 
            view_channel=True, 
            send_messages=True
        )
        print(f"Granted access to {target_user.name} in {channel.name}")        
    elif action == "revoke":
        await channel.set_permissions(target_user, overwrite=None)
        print(f"Revoked access for {target_user.name} in {channel.name}")

async def grant_channel_access(channel: discord.TextChannel, target_user: discord.Member):
    await modify_channel_access(channel, target_user, "grant")

async def revoke_channel_access(channel: discord.TextChannel, target_user: discord.Member):
    await modify_channel_access(channel, target_user, "revoke")

async def make_private_channel(guild: discord.Guild, category: discord.CategoryChannel, allowed_users: list):
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True)
    }
    
    for user in allowed_users:
        overwrites[user] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
        
    new_channel = await guild.create_text_channel(name='private', category=category, overwrites=overwrites)
    return new_channel

def get_private_channel(category: discord.CategoryChannel):
    return discord.utils.get(category.text_channels, name='private')

async def make_lobby_channel(guild: discord.Guild, category: discord.CategoryChannel):
    new_channel = await guild.create_text_channel(name='lobby', category=category)
    return new_channel

def get_lobby_channel(category: discord.CategoryChannel):
    return discord.utils.get(category.channels, name='lobby')

async def make_narration_channel(guild: discord.Guild, category: discord.CategoryChannel, name: str):
    return await guild.create_text_channel(name=name, category=category)

def get_narration_channel(category: discord.CategoryChannel, **kwargs):
    return discord.utils.get(category.channels, **kwargs)

def get_all_narration_channels(category: discord.CategoryChannel):
    return [ ch for ch in category.text_channels if ch.name not in ('private','lobby') ]

def get_all_narration_channel_names(category: discord.CategoryChannel):
    return [ ch.name for ch in get_all_narration_channels(category) ]

async def rename_channel(channel: discord.CategoryChannel | discord.TextChannel, new_name: str):
    return await channel.edit(name=new_name)

async def create_category(guild: discord.Guild, name):
    return await guild.create_category(name=name)

async def _delete_category(category: discord.CategoryChannel):
    print(f"Processing deletion for category: {category.name}")
    
    # 1. Delete all channels nested inside this category first
    for channel in category.channels:
        try:
            await channel.delete()
            print(f"  Deleted channel: {channel.name}")
        except discord.Forbidden:
            print(f"  Failed to delete channel {channel.name}: Missing Permissions.")
        except discord.HTTPException as e:
            print(f"  Failed to delete channel {channel.name}: {e}")
            
    # 2. Delete the category itself now that it is empty
    try:
        await category.delete()
        print(f"Successfully deleted category: {category.name}")
    except discord.Forbidden:
        print(f"Failed to delete category {category.name}: Missing Permissions.")
    except discord.HTTPException as e:
        print(f"Failed to delete category {category.name}: {e}")

async def delete_category(guild: discord.Guild, name: str):
    for category in list(guild.categories):
        if category.name == name:
            _delete_category(category)
            break

async def delete_all_categories(guild: discord.Guild, exempt_categories: list = []):
    deleted = []
    # Loop through a copy of the list to prevent modification bugs while deleting
    for category in list(guild.categories):
        
        if category.name in exempt_categories:
            print(f"Skipping exempt category: {category.name}")
            continue  # Do not touch this category or its channels
            
        _delete_category(category)

        deleted.append(category.name)

    return deleted
